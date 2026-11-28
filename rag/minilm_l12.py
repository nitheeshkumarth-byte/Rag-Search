"""Run the pinned MiniLM L12 and BGE Small ONNX exports locally."""

from hashlib import file_digest
from threading import Lock

import numpy as np
from onnxruntime import InferenceSession, SessionOptions
from tokenizers import Tokenizer

from .search import MiniLM


MODEL_SHA256 = "84c56795d395593cbee215e2d635a8f0ad3199ae99f99299c44cf1eaecff3ad4"


class MiniLML12(MiniLM):
    model_name = "all-MiniLM-L12-v2"
    checksum = MODEL_SHA256

    def __init__(self, model_directory):
        folder = model_directory / self.model_name
        model = folder / "model.onnx"
        tokenizer = folder / "tokenizer.json"
        if not model.is_file() or not tokenizer.is_file():
            raise ValueError(f"Model files are missing in {folder}. See the README's model setup.")
        with model.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != self.checksum:
                raise ValueError(f"{self.model_name} ONNX model checksum does not match the pinned export.")
        options = SessionOptions()
        options.intra_op_num_threads = 2
        self.session = InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}
        self.encoder = Tokenizer.from_file(str(tokenizer))
        self.encoder.enable_truncation(max_length=256)
        self.encoder.enable_padding(pad_id=0, pad_token="[PAD]")
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.lock = Lock()

    def __call__(self, texts):
        vectors = []
        with self.lock:
            for start in range(0, len(texts), 32):
                batch = self.encoder.encode_batch(texts[start:start + 32])
                masks = np.asarray([item.attention_mask for item in batch], dtype=np.int64)
                inputs = {"input_ids": np.asarray([item.ids for item in batch], dtype=np.int64),
                          "attention_mask": masks,
                          "token_type_ids": np.asarray([item.type_ids for item in batch], dtype=np.int64)}
                tokens = self.session.run(["last_hidden_state"], {name: inputs[name] for name in self.inputs})[0]
                pooled = self.pool(tokens, masks)
                normalized = pooled / np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-12)
                vectors.extend(normalized.astype(np.float32))
        return vectors

    @staticmethod
    def pool(tokens, masks):
        return (tokens * masks[..., None]).sum(axis=1) / masks.sum(axis=1)[:, None].clip(min=1)


class BGESmall(MiniLML12):
    model_name = "bge-small-en-v1.5"
    checksum = "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35"

    @staticmethod
    def pool(tokens, masks):
        return tokens[:, 0]

    def for_query(self, texts):
        return self([f"Represent this sentence for searching relevant passages: {text}" for text in texts])
