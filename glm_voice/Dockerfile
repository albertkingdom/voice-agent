FROM pytorch/pytorch:2.3.0-cuda12.1-cudnn8-devel

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends git && \
    rm -rf /var/lib/apt/lists/*

# Clone GLM-4-Voice repo — speech_tokenizer and flow_inference live here as Python modules
RUN git clone --recurse-submodules https://github.com/zai-org/GLM-4-Voice.git /app/glm4voice

# Install inference + bridge dependencies (skip torch/torchaudio — already in base image)
# Pin transformers/accelerate/bitsandbytes to versions tested with PyTorch 2.3.0
RUN pip install --no-cache-dir \
    "transformers==4.43.0" \
    "accelerate==0.29.3" \
    "bitsandbytes==0.43.1" \
    "librosa>=0.10.0" \
    soundfile \
    "huggingface-hub>=0.23.0" \
    hyperpyyaml \
    omegaconf \
    conformer \
    tqdm \
    tiktoken \
    "matcha-tts" \
    fastapi \
    "uvicorn[standard]"

WORKDIR /app

COPY voice_bridge.py /app/voice_bridge.py

EXPOSE 8000

CMD ["uvicorn", "voice_bridge:app", "--host", "0.0.0.0", "--port", "8000"]
