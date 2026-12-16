#!/usr/bin/env python3
"""本地 BGE Embedding 服务（OpenAI 兼容 /v1/embeddings）。

由 DSH 插件 Host 托管启动。环境变量：
  BGE_MODEL   默认 BAAI/bge-small-zh-v1.5
  BGE_HOST    默认 127.0.0.1
  BGE_PORT    默认 8765

Query 指令前缀由调用方 EmbeddingClient 处理，本服务不对 input 再加前缀。
"""

import os
import sys


def _missing_deps_message() -> str:
    return (
        "缺少 Embedding 依赖。请在插件目录执行：\n"
        "  .venv/bin/pip install fastapi uvicorn sentence-transformers\n"
        "或：.venv/bin/pip install '.[embedding]'"
    )


def main() -> int:
    try:
        import uvicorn
        from fastapi import FastAPI, Request
        from fastapi.responses import JSONResponse
        from sentence_transformers import SentenceTransformer
    except ImportError as e:
        print(_missing_deps_message(), file=sys.stderr)
        print(f"ImportError: {e}", file=sys.stderr)
        return 1

    model_id = os.environ.get("BGE_MODEL", "BAAI/bge-small-zh-v1.5")
    host = os.environ.get("BGE_HOST", "127.0.0.1")
    port = int(os.environ.get("BGE_PORT", "8765"))

    print(f"[bge_server] loading model: {model_id}", flush=True)
    try:
        model = SentenceTransformer(model_id)
    except Exception as e:
        print(f"[bge_server] failed to load model: {e}", file=sys.stderr, flush=True)
        return 1
    print(f"[bge_server] model ready on http://{host}:{port}", flush=True)

    app = FastAPI(title="dsh-dreaming-memory BGE")

    @app.get("/health")
    def health():
        return {"ok": True, "model": model_id}

    @app.post("/v1/embeddings")
    async def embeddings(request: Request):
        # 手动解析 JSON，避免 future annotations + 嵌套 Pydantic 被当成 query
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse(
                status_code=422,
                content={"detail": "request body must be JSON"},
            )
        if not isinstance(payload, dict):
            return JSONResponse(
                status_code=422,
                content={"detail": "request body must be an object"},
            )
        raw = payload.get("input")
        if raw is None:
            return JSONResponse(
                status_code=422,
                content={"detail": "field 'input' is required"},
            )
        texts = [raw] if isinstance(raw, str) else list(raw)
        if not texts or any(not isinstance(t, str) for t in texts):
            return JSONResponse(
                status_code=422,
                content={"detail": "'input' must be a string or list of strings"},
            )
        vecs = model.encode(texts, normalize_embeddings=True).tolist()
        return {
            "object": "list",
            "data": [
                {"object": "embedding", "index": i, "embedding": v}
                for i, v in enumerate(vecs)
            ],
            "model": payload.get("model") or model_id,
        }

    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
