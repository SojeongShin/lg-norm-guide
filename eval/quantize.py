"""KoEn-E5-Tiny(150MB)를 브라우저에서 쓸 수 있게 압축하고, 원본과 얼마나 같은 값을 내는지 비교한다.

    pip install onnxruntime==1.23.2 onnx==1.19.1 tokenizers huggingface_hub "numpy<2"
    python eval/quantize.py [저장 폴더]

압축 방법은 시험 문제 점수가 아니라, 예상 질문 일부와 규정에 없는 질문 예시를 넣었을 때
원본과 같은 벡터를 내는지(코사인 유사도)로 고른다.
"""
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.matmul_nbits_quantizer import DefaultWeightOnlyQuantConfig, MatMulNBitsQuantizer
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parent.parent
REPO = "exp-models/dragonkue-KoEn-E5-Tiny"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "eval/results/quantized")


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    src = hf_hub_download(REPO, "onnx/model.onnx")
    files = {"원본": src, "공개된 압축본": hf_hub_download(REPO, "onnx/model_qint8_arm64.onnx")}
    for name, kw in {"동적 int8 (채널별)": dict(weight_type=QuantType.QInt8, per_channel=True),
                     "동적 uint8": dict(weight_type=QuantType.QUInt8)}.items():
        files[name] = str(OUT / f"{name}.onnx")
        quantize_dynamic(src, files[name], **kw)
    # 단어 표(Gather)만 8비트로 저장한다
    files["단어 표만 8비트"] = str(OUT / "emb8.onnx")
    quantize_dynamic(src, files["단어 표만 8비트"], op_types_to_quantize=["Gather"], weight_type=QuantType.QInt8)
    # 그 위에 계산용 가중치(MatMul)를 32개씩 묶어 8비트·4비트로 저장한다. 계산 중간값은 원래 정밀도로 둔다
    for bits in (8, 4):
        q = MatMulNBitsQuantizer(onnx.load(files["단어 표만 8비트"]),
                                 algo_config=DefaultWeightOnlyQuantConfig(block_size=32, is_symmetric=True, bits=bits))
        q.process()
        files[f"단어 표 + 가중치 {bits}비트"] = str(OUT / f"nbits{bits}_emb8.onnx")
        onnx.save(q.model.model, files[f"단어 표 + 가중치 {bits}비트"])
    return files


class Embedder:
    def __init__(self, path):
        self.tok = Tokenizer.from_file(hf_hub_download(REPO, "tokenizer.json"))
        self.tok.enable_truncation(512)
        self.s = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        self.names = {i.name for i in self.s.get_inputs()}

    def __call__(self, texts):
        out = []
        for t in texts:  # 브라우저처럼 한 문장씩 넣는다
            e = self.tok.encode(t)
            ids = np.array([e.ids], dtype=np.int64)
            mask = np.array([e.attention_mask], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            h = self.s.run(None, {k: v for k, v in feed.items() if k in self.names})[0]
            v = (h * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
        return np.concatenate(out)


if __name__ == "__main__":
    inside = [q for qs in json.loads((ROOT / "corpus/questions.json").read_text(encoding="utf-8")).values() for q in qs]
    outside = [q for qs in json.loads((ROOT / "corpus/out_of_scope.json").read_text(encoding="utf-8")).values() for q in qs]
    texts = ["query: " + q for q in inside[::6] + outside]
    files = build()
    ref = Embedder(files["원본"])(texts)
    print(f"비교 문장 {len(texts)}개\n\n| 압축 방법 | 크기 | 원본과 유사도 평균 | 최소 | 문장당 |\n|---|---|---|---|---|")
    for name, path in files.items():
        e = Embedder(path)
        t = time.time()
        v = e(texts)
        ms = (time.time() - t) / len(texts) * 1000
        c = (v * ref).sum(1)
        print(f"| {name} | {os.path.getsize(path) / 1e6:.1f}MB | {c.mean():.4f} | {c.min():.4f} | {ms:.0f}ms |", flush=True)
