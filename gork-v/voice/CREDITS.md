# Gork V voice credits

Every spoken line in Gork V is synthetic speech generated offline for Gork V. No human voice actor was recorded and no real person's voice was cloned for this game. The game ships only the finished audio; the speech model and its tools are not included.

## Speech model

| Component | Author | License |
| --- | --- | --- |
| [Kokoro-82M v1.0](https://huggingface.co/hexgrad/Kokoro-82M) model weights and voicepacks | hexgrad | [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) |
| [Kokoro-82M-v1.0-ONNX](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX) ONNX conversion | onnx-community | [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) |
| [kokoro-js](https://github.com/hexgrad/kokoro/tree/main/kokoro.js) inference library (used only to generate the clips) | hexgrad, Xenova | [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) |

Kokoro is built on the [StyleTTS 2](https://github.com/yl4579/StyleTTS2) architecture by Li et al. Its author states that the model was trained on permissive and non-copyrighted audio and welcomes its use in commercial projects.

## Training data attribution

The Kokoro model card credits the following Creative Commons audio as part of the v1.0 training data:

| Audio data | License |
| --- | --- |
| [Koniwa](https://github.com/koniwa/koniwa) `tnc` | [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) |
| [SIWIS French Speech Synthesis Database](https://datashare.ed.ac.uk/handle/10283/2353) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

## Processing

The generated speech was pitch shifted, equalized, saturated, layered, reverberated and loudness normalized with [FFmpeg](https://ffmpeg.org/). The reverb impulse responses were synthesized for this game.

## Casting

Each character uses a blend of Kokoro's built-in voicepacks.

| Character | Voicepacks |
| --- | --- |
| Narrator | `bm_george` 65%, `bm_fable` 35% |
| Gork V | `am_fenrir` 55%, `am_michael` 25%, `am_onyx` 20% |
| Dame Lyra | `bf_emma` 85%, `bf_isabella` 15% |
| Bromm Flintbeard | `bm_fable` 60%, `bm_lewis` 40% |
| Zephyra | `af_heart` 85%, `af_nicole` 15% |
| Gnashjaw | `am_fenrir` 60%, `am_onyx` 40% |
| Vaelith | `bm_lewis` 55%, `bm_george` 45% |
| Queen Ssyra | `af_bella` 55%, `af_kore` 45% |
| Thane Morgrimm | `am_puck` 65%, `am_michael` 35% |
| Xal’gorath | `am_michael` 60%, `am_onyx` 25%, `am_fenrir` 15% |
