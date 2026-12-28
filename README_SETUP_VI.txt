HƯỚNG DẪN ĐƯA BOT LÊN GITHUB + RENDER (gói $7/tháng, treo 24/7)
=================================================================

Bộ file cần đưa lên repo gồm 3 file:
  - bot.py             (file bạn gửi, giữ nguyên)
  - requirements.txt   (để Render cài thư viện requests)
  - render.yaml        (tuỳ chọn: dùng nếu muốn Render tự tạo service + ổ đĩa)

-----------------------------------------------------------------
PHẦN 1 — CHUẨN BỊ 3 THỨ TRƯỚC KHI DEPLOY
-----------------------------------------------------------------

1) BOT_TOKEN
   - Mở Telegram, chat với @BotFather → /newbot (hoặc /token nếu đã có bot)
   - Copy chuỗi dạng 123456789:AAEhBOweik...

2) ADMIN_ID (Telegram user id của bạn)
   - Chat với @userinfobot trên Telegram → nó trả về "Id: 123456789"
   - Đây là số, không phải @username

3) SOLVER_KEY (không bắt buộc lúc deploy)
   - Lấy ở https://solvercf.com/token/extension
   - Sau khi bot chạy vẫn vào menu "🔑 Solver key" trong bot để dán vào được.

LƯU Ý: không dán token vào code, chỉ điền trong phần Environment Variables của Render.

-----------------------------------------------------------------
PHẦN 2 — ĐƯA FILE LÊN GITHUB
-----------------------------------------------------------------

A. Tạo repo
   1. Vào https://github.com → đăng nhập
   2. Bấm dấu + (góc phải trên) → New repository
   3. Repository name: buff-tiktok-bot (tên gì cũng được)
   4. Chọn Private (nên để Private)
   5. Bấm Create repository

B. Upload file (cách nhanh, không cần cài git)
   1. Trong trang repo vừa tạo, bấm "uploading an existing file"
      (hoặc Add file → Upload files)
   2. Kéo thả CẢ 3 file: bot.py, requirements.txt, render.yaml
   3. Ô "Commit changes" gõ: init
   4. Bấm Commit changes

   (Nếu thích dùng dòng lệnh:
      git init
      git add bot.py requirements.txt render.yaml
      git commit -m "init"
      git branch -M main
      git remote add origin https://github.com/<tên-bạn>/buff-tiktok-bot.git
      git push -u origin main )

-----------------------------------------------------------------
PHẦN 3 — TẠO SERVICE TRÊN RENDER
-----------------------------------------------------------------

1. Vào https://render.com → đăng nhập bằng GitHub (Sign in with GitHub)
2. Bấm "New +" → chọn "Web Service"
3. Chọn "Git Provider: GitHub" → cấp quyền cho Render đọc repo
   (chọn repo buff-tiktok-bot vừa tạo)
4. Điền cấu hình:

   Name              : buff-tiktok-bot
   Region            : Singapore (gần VN nhất)
   Branch            : main
   Runtime           : Python 3
   Build Command     : pip install -r requirements.txt
   Start Command     : python bot.py
   Instance Type     : Starter — $7/month  (KHÔNG chọn Free, Free sẽ ngủ)
   Health Check Path : /

   (Nếu Render đã tự đọc file render.yaml và hiện các ô này sẵn thì
    chỉ cần kiểm tra lại cho khớp.)

5. Kéo xuống mục "Environment Variables" → Add Environment Variable:

   Key            Value
   ------------   ---------------------
   BOT_TOKEN      token của BotFather
   ADMIN_ID       id số của bạn (vd 123456789)
   DATA_DIR       /data
   SOLVER_KEY     (tuỳ chọn, có thể để trống)
   PYTHON_VERSION 3.11.9

6. THÊM Ổ ĐĨA LƯU DỮ LIỆU (để không mất proxy/targets/key khi restart)
   - Vẫn trong trang tạo service, kéo xuống "Advanced" → "Add Disk"
   - Name      : botdata
   - Mount Path: /data
   - Size      : 1 GB  (khoảng $0.25/tháng)
   - Bấm "Add Disk"

   Không thêm disk vẫn chạy được, nhưng mỗi lần deploy/restart bot sẽ
   mất hết danh sách proxy, targets và key đã nhập.

7. Bấm "Create Web Service" (hoặc "Deploy Web Service")

-----------------------------------------------------------------
PHẦN 4 — KIỂM TRA BOT ĐÃ SỐNG
-----------------------------------------------------------------

1. Ở trang service trên Render → tab "Logs", đợi tới khi thấy:
     ✅ Bot: @tenbotcuaban
     ▶ Healthcheck on 0.0.0.0:xxxx
     ▶ Bot polling...
   Trạng thái trên đầu trang chuyển "Live" là xong.

2. Mở Telegram → bấm Start với bot → bot gửi menu là chạy được.
   Đồng thời tài khoản ADMIN_ID sẽ nhận tin "🤖 Bot đã online".

3. Nếu Logs báo "❌ Thiếu BOT_TOKEN" / "Thiếu ADMIN_ID" →
   kiểm tra lại Environment Variables (sửa xong Render tự deploy lại).

4. Nếu Logs báo "❌ BOT_TOKEN sai" → token copy thiếu/dính dấu cách,
   hoặc bot đang có instance khác chạy cùng token (tắt bản cũ đi,
   Chỉ được 1 nơi polling cùng token).

-----------------------------------------------------------------
PHẦN 5 — CHI PHÍ & LƯU Ý
-----------------------------------------------------------------

- Starter Web Service: $7/tháng → chạy 24/7, không bị sleep.
- Disk 1 GB: ~$0.25/tháng → tổng ~$7.25/tháng.
  (Bỏ disk được, nhưng dữ liệu sẽ reset mỗi lần deploy.)
- Cập nhật code sau này: sửa file trên GitHub → Render tự build & deploy lại.
- Xem log lỗi: tab Logs trên Render, hoặc menu "📜 Log" ngay trong bot.
- Muốn tạm dừng: Render → nút "Suspend".
- Giữ repo Private, đừng để lộ token trong code/repo công khai.
