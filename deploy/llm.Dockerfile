# The LLM: llama.cpp's server with one small open model inside, Qwen3.5 4B, 3 GB. The build stops if the file is not the expected one.
# Another model means other answers: measure it with evaluation/interpreter.py and change MODEL in workers/llm_gateway/local.py.
FROM ghcr.io/ggml-org/llama.cpp:server-b13810@sha256:78a923e719db95803ffc5d1ab7f2c34e75eaebf12aad0d22e4eeb2ecc6d1c97c
ADD --chmod=755 --checksum=sha256:217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14 \
    https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/resolve/8d43d974efc48399cb58957ad49c8b26bf5a109c/Qwen3.5-4B-Q4_K_M.gguf /models/llm.gguf
USER 65534
# It is rarely asked, so it gives its memory back after two quiet minutes. The next question loads it again.
# "dio" reads the file without keeping a second copy of it in memory: 4 GB instead of 5, with the same answers.
CMD ["--model", "/models/llm.gguf", "--host", "0.0.0.0", "--port", "8119", "--ctx-size", "8192", "--parallel", "1", \
     "--jinja", "--cache-ram", "0", "--load-mode", "dio", "--sleep-idle-seconds", "120"]
