# M10 Scoring Model: the fine-tuned 1.5B model (QLoRA, merged, GGUF q4_k_m) served on CPU by
# llama.cpp's server, which speaks the OpenAI chat API that M9 already uses.
#   GET /health  200 when the model is loaded (503 while loading): readiness and liveness.
#   POST /v1/chat/completions  one score; M9's /score sends its rubric prompt here first
#   and falls back to the hosted model on invalid output (Project Guide 6.2).
# The weights are not in Git: the build downloads the release asset and checks its sha256.
#   docker build -f services/model/Dockerfile -t ideagate-model:<sha> \
#     --build-arg MODEL_URL=<release asset url> --build-arg MODEL_SHA256=<sha256> .

# Pinned by digest only (the `server` tag this digest came from can move).
FROM ghcr.io/ggml-org/llama.cpp@sha256:274fd90110965ee3c3bf519894745d139eb537c2ea045225c86a9fec8601a21c

# Defaults: the v1 release asset (finetune/train_settings.json has how it was trained).
ARG MODEL_URL=https://github.com/AW2522/IDEAGATE/releases/download/model-scorer-v1/ideagate-scorer-v1.q4_k_m.gguf
ARG MODEL_SHA256=33888d07e6ede965be653ac6bee76f94feef7d3a5571d9b15643b34a29d9c864
# ADD leaves a downloaded file and the folder it creates root-only: open both to the
# non-root user (the chmod on the folder alone is a tiny layer; the file is not copied again).
ADD --checksum=sha256:${MODEL_SHA256} --chmod=0444 ${MODEL_URL} /models/scorer.gguf
RUN chmod 0755 /models

USER 10001
EXPOSE 8000
# 2 threads match the pod's CPU limit; 4096 tokens fit the longest scoring prompt (~1,300).
CMD ["-m", "/models/scorer.gguf", "--host", "0.0.0.0", "--port", "8000", \
     "--ctx-size", "4096", "--threads", "2", "--parallel", "1", "--alias", "scorer-lora@v1"]
