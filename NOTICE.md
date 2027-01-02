# 第三方聲明

本專案的程式碼以 MIT 授權釋出（見 [LICENSE](LICENSE)）。以下是使用或參考的第三方作品與授權。

## 隨本專案散布

| 作品 | 用途 | 授權 |
| --- | --- | --- |
| [ML2021_ASR_ST](https://huggingface.co/datasets/ky552/ML2021_ASR_ST) test 分割的 12 句錄音與逐字稿 | 自動調校用的範例語音 `app/assets/tune-sample.ogg` 與參考逐字稿 `app/assets/tune-sample.json` | MIT，出處與引用方式見 [app/assets/NOTICE.md](app/assets/NOTICE.md) |
| [思源黑體 Noto Sans TC](https://github.com/notofonts/noto-cjk) 的字形 | 網頁 2027 新年裝扮的針織字樣 `static/newyear-2027-charts.js`，由字形轉成 24×24 的圖樣 | SIL Open Font License 1.1，見[授權全文](https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/LICENSE) |
| 傳統唸謠〈初一早〉 | 網頁 2027 新年裝扮每天的字句 `static/newyear-2027-days.js` | 公有領域 |
| [昭源環方 Chiron GoRound TC](https://github.com/chiron-fonts/chiron-go-round-tc) 的字型子集 | 專案網站的字型 `site/fonts/chiron-goround-tc.woff2` | SIL Open Font License 1.1，見 [site/fonts/OFL.txt](site/fonts/OFL.txt) |
| Joseph Sardin 的貓叫聲（[BigSoundBank](https://bigsoundbank.com/)） | 專案網站的音效 `site/audio/meow/`，以及網頁 2027 新年裝扮的貓叫聲 `static/newyear-2027-meow.mp3` | CC0 |
| Pufermufin 的古箏取樣「LOVELY CHINESE GUZHENG PLUCKED」（[Freesound](https://freesound.org/)） | 專案網站的弦音 `site/audio/strings/`，以及網頁 2027 新年裝扮的古箏聲 `static/newyear-2027-done.mp3`、`static/newyear-2027-notes.mp3` | CC0 1.0 |
| [Karoryfer Meatbass](https://github.com/sfzinstruments/karoryfer.meatbass)、[VSCO 2 CE](https://github.com/sgossner/VSCO-2-CE)、[VCSL](https://github.com/sgossner/VCSL) 與 [Virtuosity Drums](https://github.com/sfzinstruments/virtuosity_drums) 的樂器取樣 | 專案網站的配樂 `site/audio/steps-*.mp3`（樂譜自行編寫）與音效 `site/audio/fx/` | CC0 1.0 |
| 鄧雨賢的〈望春風〉、〈雨夜花〉旋律與宜蘭民謠〈丟丟銅仔〉旋律 | 專案網站的古箏曲 `site/data.js`，只有旋律，沒有歌詞 | 公有領域（鄧雨賢於 1944 年過世；〈丟丟銅仔〉為傳統民謠） |
| 教育部《[臺灣台語常用詞辭典](https://sutian.moe.edu.tw/)》的 3 句例句與錄音 | 專案網站的台語示範 `site/audio/taigi/`，檔案未改動 | [創用 CC 姓名標示-禁止改作 3.0 臺灣](https://creativecommons.org/licenses/by-nd/3.0/tw/) |

## 參考的程式碼

| 作品 | 用途 | 授權 |
| --- | --- | --- |
| [mtkresearch/Breeze-ASR-25](https://github.com/mtkresearch/Breeze-ASR-25) 的 [`run.py`](https://github.com/mtkresearch/Breeze-ASR-25/blob/main/run.py) | PyTorch 推論沿用其 transformers pipeline 設定（`chunk_length_s=0` 的逐段長音訊解碼） | MIT，Copyright (c) 2025 mtkresearch |

## 執行時下載（不隨本專案散布）

| 作品 | 用途 | 授權 |
| --- | --- | --- |
| [MediaTek-Research/Breeze-ASR-25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25) | 語音辨識模型 | Apache-2.0 |
| [MediaTek-Research/Breeze-ASR-26](https://huggingface.co/MediaTek-Research/Breeze-ASR-26) | 語音辨識模型 | Apache-2.0 |
| [csukuangfj/sherpa-onnx-pyannote-segmentation-3-0](https://huggingface.co/csukuangfj/sherpa-onnx-pyannote-segmentation-3-0)（[pyannote segmentation 3.0](https://huggingface.co/pyannote/segmentation-3.0) 的 ONNX 版） | 說話者分段 | MIT |
| [csukuangfj/speaker-embedding-models](https://huggingface.co/csukuangfj/speaker-embedding-models) 的 [3D-Speaker](https://github.com/modelscope/3D-Speaker) ERes2Net（ONNX 版） | 聲紋 | 原始模型為 Apache-2.0；ONNX 轉檔的 repo 未附授權檔 |
| [csukuangfj/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12](https://huggingface.co/csukuangfj/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12)（FunASR 的 [CT-Transformer 標點模型](https://modelscope.cn/models/iic/punc_ct-transformer_zh-cn-common-vocab272727-pytorch)，ONNX 版） | 自動標點 | 原始模型的模型卡標示 Apache-2.0；ONNX 轉檔的 repo 未附授權檔 |
| Python 套件（見 `pyproject.toml` 與 `uv.lock`） | 執行環境 | 各自的授權 |

Docker 映像檔另外安裝 Debian 的 `fonts-noto-cjk`（SIL Open Font License 1.1），用來燒錄字幕。

`imageio-ffmpeg` 會在安裝時下載 ffmpeg 執行檔，ffmpeg 依編譯方式為 LGPL 或 GPL。原始碼 repo 不含 ffmpeg；散布包含它的 Docker 映像檔時，要一併遵守 ffmpeg 的授權。

## 商標

Breeze ASR 是 MediaTek Research 的模型名稱。本專案是非官方應用，與 MediaTek 無關，也未經其背書。
