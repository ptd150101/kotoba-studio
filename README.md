# Kotoba Studio

Website học tiếng Nhật từ video, chạy trên máy cá nhân. Frontend React + TypeScript + Vite; backend FastAPI + SQLite + FFmpeg. Giao diện tiếng Việt, tiếng Anh, tiếng Nhật; sáng/tối. Các menu chọn dùng component Select theo cấu trúc shadcn/ui trên Radix, đồng bộ giao diện và thao tác bàn phím.

## Chạy trên Windows 10/11

Cần cài Python 3.11+, `uv`, Node.js 20+ và FFmpeg. Kiểm tra `ffmpeg` và `ffprobe` chạy được trong Terminal; bản FFmpeg cần hỗ trợ bộ lọc `ass`/libass để xuất video có phụ đề.

Mở PowerShell trong thư mục `kotoba-studio`, chạy lần đầu:

```powershell
.\scripts\setup-windows.cmd
```

Script này chạy `uv sync --project backend --extra test --inexact` để cài backend, PyTorch CUDA, FireRedVAD, Ruby-ASR, Qwen aligner, pyannote và các thư viện mặc định. Sau đó tải trọng số của các model mặc định, gồm Hy-MT3 GGUF và bản Transformers dự phòng, cài bản llama.cpp CUDA từ GitHub chính thức, rồi chạy `npm ci` cho giao diện. Việc tải model tốn nhiều GB và cần Internet. Có thể chạy lại để tiếp tục khi tải gián đoạn. Nếu tự chạy riêng `uv sync --project backend`, lệnh đó **chỉ cài thư viện Python**; chạy tiếp `backend\.venv\Scripts\python.exe -m app.bootstrap_models` để tải trọng số.

PyTorch được lấy từ index CUDA 12.8. Máy cần driver NVIDIA tương thích; script kiểm tra `torch.cuda.is_available()` và dừng với thông báo nếu GPU chưa dùng được. Model pyannote có điều kiện truy cập: chấp nhận điều khoản trên Hugging Face, sau đó nhập HF token trong popup Cài đặt. Token được lưu qua Windows Credential Manager.

Sau đó chạy:

```powershell
.\scripts\start-windows.cmd
```

Mở **http://127.0.0.1:5173**. Lệnh này chạy API tại cổng 8000 và giao diện tại cổng 5173 trong cùng cửa sổ; nhấn `Ctrl+C` để dừng. Không cần Bash, WSL hay Docker. Mở file `scripts\start-windows.cmd` cũng được nếu đã cài xong các phụ thuộc.

Video và SQLite lưu trong `backend\data`. Có thể đổi vị trí bằng biến môi trường `KOTOBA_DATA` trước khi khởi chạy.

## Những gì dùng được ngay

- Tải MP4/MKV/MOV/M4V/WebM (tối đa 2 GB); kiểm tra track và chọn kênh Left/Right/Mix. FFmpeg tạo video xem trước theo track/kênh đã chọn.
- Xem và sửa từng câu tiếng Nhật với Furigana, bản dịch Việt, người nói, thời gian và dấu cần xem lại. Danh sách cần xem lại tổng hợp các bài đã lưu.
- Trình xem tua và đổi tốc độ; phụ đề chạy theo `video.currentTime`. Nếu có timing từng từ, Kanji và Furigana cùng đổi màu karaoke.
- Xuất ASS, lesson JSON, Anki CSV và MP4 đốt phụ đề. FFmpeg thử `h264_nvenc`, nếu không được sẽ dùng `libx264`.
- Bài học mẫu được đánh dấu riêng, không có audio/video thật.

## Bộ xử lý AI mặc định

Sau setup, launcher Windows tự trỏ `KOTOBA_WORKER` đến worker cục bộ. Mặc định dùng FireRedVAD, Ruby-ASR, Qwen Forced Aligner và Hy-MT3 Q8 GGUF. Chế độ phân biệt người nói Auto thử Nemotron trong bộ chạy Transformers riêng, sau đó dùng pyannote nếu đã chấp nhận điều khoản và nhập HF token; nếu không có provider khả dụng, câu được đánh dấu cần xem lại và quá trình tạo phụ đề vẫn tiếp tục. Worker dùng Hy-MT3 Transformers để dịch ngay khi chưa có máy chủ llama.cpp. Launcher Windows tự khởi chạy llama.cpp với Hy-MT3 Q8 ở `127.0.0.1:8081` và dừng nó khi thoát. Worker ưu tiên dùng GGUF Q8; nếu dịch vụ chưa sẵn sàng hoặc gặp lỗi, nó dùng bản Transformers dự phòng. Log llama.cpp ở `backend\data\llama-server.log`. Có thể đổi qua `KOTOBA_TRANSLATION_URL` và `KOTOBA_TRANSLATION_MODEL`.

Các provider khác như Silero/WebRTC VAD chỉ cài khi người dùng bấm **Cài đặt** trên website. Không chạy lại `uv sync` mặc định ở chế độ exact sau khi cài thêm provider, vì uv có thể gỡ các gói ngoài project; script setup dùng `--inexact` để giữ chúng. Nemotron dùng bộ chạy Transformers riêng vì qwen-asr pin Transformers 4.57.6; có thể cài bộ chạy và trọng số từ Cài đặt. Worker/model thật trên RTX 3060 Windows chưa được xác nhận trong môi trường tạo dự án.

Hiện chưa có job queue cho video dài, chưa xác nhận suy luận trên RTX 3060 Windows, và ASS chưa căn từng Furigana chính xác như trình xem web. Để triển khai cho nhiều người, cần thêm xác thực và hàng đợi xử lý.

## Kiểm thử trên Windows

Mở website bằng `start-windows.cmd` ở một terminal; terminal khác chạy:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q
npm run build --prefix frontend
npm exec --prefix frontend -- playwright install chromium
npm run test --prefix frontend
```

Playwright kiểm tra chuyển ngôn ngữ/sáng tối, chiều ngang mobile, Furigana và thao tác tải video–thêm câu–xuất dữ liệu. Nếu cần đổi cổng test, đặt `PLAYWRIGHT_BASE_URL`. Trong môi trường tạo dự án, backend đạt 6/6 bài test và frontend build thành công; Chromium cục bộ không tải được vì HTTP 403, nên Playwright test suite chưa chạy tự động tại đây. Giao diện cài đặt, lựa chọn đã lưu, menu video và chế độ toàn màn hình dự phòng đã được thử bằng Playwright trên trình duyệt có sẵn.

## Chạy trên Linux/macOS

Dùng `backend/.venv/bin/python` thay cho `backend\.venv\Scripts\python.exe`, cài phụ thuộc như trên rồi chạy `bash scripts/dev.sh --host 127.0.0.1 --port 5173`. Worker tương ứng là `scripts/run-ai-worker.sh`.

### Cài đặt công cụ AI trên Windows

Mở **Cài đặt** trong sidebar để chọn VAD, diarization, ASR, forced alignment và dịch. Ứng dụng kiểm tra thư viện, trọng số model và dịch vụ dịch trên máy đang chạy backend. Bấm **Cài đặt** bên cạnh công cụ thay thế còn thiếu để cài thư viện từ PyPI và tải model từ Hugging Face. Việc tải các model lớn cần kết nối Internet, dung lượng đĩa và có thể mất nhiều thời gian. pyannote yêu cầu chấp nhận điều kiện truy cập model và nhập HF token trong popup trên website. Với Hy-MT3 GGUF, nút cài tải model; setup lần đầu cũng tải bản Transformers để dịch khi không chạy máy chủ llama.cpp. Launcher Windows tự cấu hình `KOTOBA_WORKER`; có thể ghi đè biến môi trường nếu muốn dùng worker khác. GPU và PyTorch CUDA phải được cấu hình phù hợp trên máy. Chỉ các provider đã được worker tích hợp mới xuất hiện trong lựa chọn.

Trình phát có nút toàn màn hình, tốc độ phát, phụ đề song ngữ/tiếng Nhật/tắt, âm lượng, lặp câu, chế độ rạp và hình trong hình nếu trình duyệt hỗ trợ. Phím tắt khi focus trình phát: `K`, `F`, `M`, `←`, `→`.

WebRTC VAD dùng gói `webrtcvad-wheels` có bản Windows. TEN VAD chưa có luồng cài đặt và suy luận Windows được kiểm thử trong worker này, nên chưa xuất hiện như lựa chọn khả dụng.

Ruby-ASR tạo Furigana vẫn chạy qua PyTorch/qwen-asr. llama.cpp có hỗ trợ Qwen3-ASR GGUF thông thường, nhưng không thay thế được biến thể Ruby-ASR này trong pipeline hiện tại.

### Xử lý và ôn tập

Tải video lên có thanh tiến độ. Sau khi chọn đúng audio, bấm **Tạo phụ đề bằng AI**: tác vụ chạy nền và trạng thái lưu trong SQLite; có thể rời trang rồi mở lại để xem bước xử lý, hủy hoặc thử lại. Sau khi khởi động lại ứng dụng, tác vụ bị gián đoạn được đánh dấu để thử lại; transcript cũ chỉ được thay khi tác vụ hoàn tất. Máy chạy một pipeline GPU tại một thời điểm.

Trong danh sách câu, bấm vào câu để tua video, dùng nút lặp câu trong trình phát; bấm chỉnh sửa để sửa Kanji, cách đọc và bản dịch. **Đồng bộ lại thời gian** chỉ chạy aligner cho câu hiện tại. Xuất **Anki kèm âm thanh** để nhận ZIP gồm CSV và clip MP3; nhập CSV vào Anki và đặt clip vào thư mục collection.media. Màn Cài đặt báo FFmpeg, CUDA, GPU, VRAM và dung lượng đĩa. Bản hiển thị ASS dùng vị trí riêng cho từng furigana; hãy xem thử MP4 trên Windows trước khi chia sẻ vì kích thước font có thể khác giữa máy.
