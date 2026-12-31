# Reader A: llama.cpp's server with the two model files inside, 1.8 GB. The build stops if a file is not the expected one.
# Mode 755, because ADD gives the same mode to the folder it creates, which the server must be able to enter.
FROM ghcr.io/ggml-org/llama.cpp:server-b13810@sha256:78a923e719db95803ffc5d1ab7f2c34e75eaebf12aad0d22e4eeb2ecc6d1c97c
ADD --chmod=755 --checksum=sha256:01583c92c074f87c87b6b79f40097848fdc79c752eb312dd77dfed4af61414ac \
    https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF/resolve/160d75aebaf1c56c6bd3b8b195e14d2a2b9b52a2/PaddleOCR-VL-1.8-GGUF.gguf /models/reader-a.gguf
ADD --chmod=755 --checksum=sha256:7562bdda11508e21e988791409a01b2e65a7e7dd97d8ecd5baec475ec76ab567 \
    https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF/resolve/160d75aebaf1c56c6bd3b8b195e14d2a2b9b52a2/PaddleOCR-VL-1.8-GGUF-mmproj.gguf /models/reader-a-eyes.gguf
USER 65534
# It gives its memory back after ten quiet minutes, for example while the graphics card does the reading. --special keeps the marks that say where each text is on the page.
CMD ["--model", "/models/reader-a.gguf", "--mmproj", "/models/reader-a-eyes.gguf", "--host", "0.0.0.0", "--port", "8120", \
     "--ctx-size", "16384", "--parallel", "1", "--special", "--sleep-idle-seconds", "600"]
