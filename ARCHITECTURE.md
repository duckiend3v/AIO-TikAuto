Thiết kế AIO-TikAuto
Tôi đề xuất FastAPI + PostgreSQL quản lý tài khoản, thuê bao và phiên thiết bị. React cung cấp Web Admin. PyQt6 + Python + SQLite chạy trên máy khách, với giao diện tách khỏi bộ điều phối tác vụ và các tích hợp bên ngoài.

Bản thiết kế dùng bốn mặc định để bạn duyệt:
Quyết định	Mặc định đề xuất
Khóa thiết bị	Mỗi tài khoản có tối đa 1 thiết bị đã đăng ký, có thể tăng lên N. Khi đủ chỗ, mặc định từ chối thiết bị mới. Có thể cấu hình thay thiết bị đăng ký lâu nhất.
Phạm vi quota	max_accounts và max_workers áp dụng trên từng máy. Nếu gói cho phép N máy, tổng số worker có thể lên đến N × max_workers.
Heartbeat	Gửi mỗi 5 phút. Mỗi phản hồi thành công cấp quyền chạy tối đa 6 phút, giới hạn thêm bởi thời điểm hết hạn thuê bao.
Khi mất quyền chạy	Desktop khóa việc tạo tác vụ, dừng toàn bộ worker và trở về màn hình đăng nhập. Khi nhận lỗi thu hồi từ server, Desktop bắt đầu dừng ngay.


1. Cấu trúc Monorepo
AIO-TikAuto/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/v1/
│   │   │   ├── desktop/          # Login, refresh, heartbeat, logout
│   │   │   └── admin/            # Khách hàng, gói, thiết bị, lịch sử
│   │   ├── auth/                 # Mật khẩu, JWT, phiên và phân quyền
│   │   ├── licensing/            # Thuê bao, quota, cấp quyền chạy
│   │   ├── devices/              # Đăng ký, giới hạn và reset HWID
│   │   ├── audit/                # Nhật ký đăng nhập và thao tác quản trị
│   │   └── db/                   # SQLAlchemy models và DB session
│   ├── migrations/               # Alembic
│   ├── tests/
│   └── pyproject.toml
├── web-admin/
│   ├── src/
│   │   ├── api/
│   │   ├── auth/
│   │   ├── components/
│   │   └── features/
│   │       ├── customers/
│   │       ├── plans/
│   │       ├── devices/
│   │       └── activity/
│   └── package.json
├── desktop-client/
│   ├── src/tikauto/
│   │   ├── main.py
│   │   ├── ui/                   # Đăng nhập, bảng tài khoản, tác vụ, log
│   │   ├── core/
│   │   │   ├── licensing/        # Heartbeat và thời hạn quyền chạy
│   │   │   ├── accounts/         # Nhập/xuất, ánh xạ cột, kiểm tra quota
│   │   │   └── workers/          # Hàng đợi, Start/Pause/Stop, sự kiện
│   │   ├── integrations/         # Adapter tích hợp tác vụ bên ngoài
│   │   └── infrastructure/       # REST client, SQLite, kho bí mật hệ điều hành
│   ├── migrations/
│   ├── packaging/                # Cấu hình đóng gói Windows .exe
│   ├── tests/
│   └── pyproject.toml
└── README.md
Backend dùng một ứng dụng FastAPI với hai nhóm route. JWT Desktop và phiên Web Admin có phạm vi riêng. Các route quản trị kiểm tra vai trò admin ở Backend. Web Admin cho phép tạo tài khoản, gia hạn, đổi gói, khóa hoặc mở khóa, reset thiết bị và xem trạng thái cùng lịch sử đăng nhập. Mỗi thao tác thay đổi được ghi audit với người thực hiện, đối tượng và thời điểm.

Desktop dùng PyQt6 để hiển thị và nhận lệnh. core thuần Python quản lý quyền chạy, trạng thái tác vụ và phát sự kiện cho UI. Mỗi tác vụ đang chạy giữ một tài khoản và có thể giữ một cấu hình kết nối riêng. Pause đưa tác vụ về điểm dừng an toàn và vẫn giữ slot. Stop hủy tác vụ, đóng tài nguyên rồi giải phóng slot. Bộ điều phối áp dụng cùng cơ chế cho lệnh dừng một tác vụ và lệnh dừng toàn bộ. Cấu trúc này cho phép đóng gói hoặc obfuscate core độc lập với UI.

Các nhóm nghiệp vụ được đưa vào integrations/ qua adapter có timeout, tín hiệu hủy, báo tiến độ và khai báo tính năng cần cấp quyền. Ví dụ, TikTok cung cấp Content Posting API cho đăng nội dung và Display API cho hồ sơ cùng metadata video của nhà sáng tạo. Mỗi adapter được bật theo quyền của gói và phạm vi mà tích hợp hỗ trợ. Content Posting API · Display API
2. Database Schema
PostgreSQL trên Server
Dùng UUID cho khóa chính và timestamptz cho thời gian. Tách thiết bị đã đăng ký khỏi phiên đăng nhập để có thể thu hồi phiên ngay, đồng thời giữ lịch sử thiết bị.
Bảng	Trường chính	Quy tắc
users	id, username, email, password_hash, role, status, auth_version, created_at, updated_at	Username và email duy nhất sau khi chuẩn hóa. status là active hoặc locked. Băm mật khẩu bằng Argon2id. Tăng auth_version khi đổi mật khẩu hoặc khóa tài khoản.
plans	id, code, name, max_devices, max_accounts, max_workers, device_limit_policy, feature_flags, is_active	code duy nhất. device_limit_policy là reject_new hoặc replace_oldest. Các giới hạn có CHECK phù hợp.
subscriptions	id, user_id, plan_id, starts_at, expires_at, ended_at, created_at	Mỗi khách có tối đa một bản ghi chưa kết thúc, bằng unique index có điều kiện ended_at IS NULL. Gói có hiệu lực khi starts_at ≤ now < expires_at và chưa kết thúc.
devices	id, user_id, hwid_digest, label, created_at, last_seen_at, revoked_at	Mỗi cặp khách hàng và HWID có tối đa một đăng ký chưa bị thu hồi. Logout kết thúc phiên. Reset HWID thu hồi đăng ký và các phiên của thiết bị.
sessions	id, user_id, device_id, auth_version, refresh_token_hash, created_at, expires_at, last_seen_at, lease_expires_at, revoked_at, revoked_reason	Một phiên Desktop chưa bị thu hồi trên mỗi thiết bị. Đăng nhập lại trên cùng máy thay phiên cũ. Refresh token được xoay khi gia hạn và chỉ lưu bản băm ở server.
activity_logs	id, actor_user_id, subject_user_id, device_id, session_id, event_type, result, reason_code, metadata, created_at	Ghi đăng nhập thành công hoặc thất bại, đổi mật khẩu, khóa, gia hạn, đổi gói, thay và reset thiết bị. Lập chỉ mục theo (subject_user_id, created_at) để truy vấn lịch sử.


Quy tắc xử lý đồng thời và thay đổi gói
- Login trên thiết bị mới, reset HWID, khóa tài khoản và đổi gói đều khóa cùng bản ghi users trong transaction trước khi sửa đăng ký hoặc phiên. Hai lượt đăng nhập đồng thời vì vậy được xét lần lượt khi tranh slot cuối. PostgreSQL row-level locks
- Gia hạn cập nhật expires_at và ghi audit trong cùng transaction. Đổi gói kết thúc bản ghi thuê bao hiện tại và tạo bản ghi mới. Nếu gói mới giảm số thiết bị, giữ các thiết bị đăng ký gần đây nhất và thu hồi phần vượt giới hạn trong cùng transaction.
- Server lưu digest HWID theo từng khách hàng, tạo bằng HMAC với khóa phía server. HWID là tín hiệu nhận diện do Desktop cung cấp và có thể thay đổi khi phần cứng thay đổi. Reset HWID là đường xử lý khi khách đổi máy.
- Web Admin tính Online khi tài khoản có ít nhất một phiên Desktop còn hiệu lực và quyền chạy của phiên chưa hết hạn. Logout, khóa tài khoản, reset thiết bị và hết hạn thuê bao đều ảnh hưởng trực tiếp đến trạng thái này. Heartbeat cập nhật last_seen_at thay vì chèn một dòng audit cho mỗi lần ping.
SQLite trên Desktop
Các bảng thuộc một hồ sơ khách hàng có owner_user_id lấy từ phiên đã xác thực. Truy vấn và xuất dữ liệu chỉ dùng phạm vi hồ sơ đang đăng nhập.
Bảng	Dữ liệu lưu
settings	Cài đặt chung của ứng dụng. Cài đặt nghiệp vụ theo khách hàng dùng owner_user_id.
license_cache	Gói, hạn dùng, quota, tính năng và lần đồng bộ gần nhất. Cache dùng để hiển thị. Quyền chạy được cấp qua login hoặc heartbeat.
managed_accounts	owner_user_id, external_id, thông tin hiển thị, email, registered_at, country, status, secret_ref, proxy_id, updated_at. Unique theo (owner_user_id, external_id).
proxies	owner_user_id, loại HTTP hoặc SOCKS5, host, port, nhãn và tham chiếu thông tin xác thực.
jobs	id, owner_user_id, account_id, kind, cấu hình tác vụ, trạng thái, tiến độ và thời điểm. Tác vụ đang chạy khi app thoát bất thường được đánh dấu interrupted khi mở lại.
job_events	job_id, thời điểm, mức log, mã sự kiện và dữ liệu hiển thị trên bảng log.
collected_targets	Định danh mục tiêu, nguồn, thời điểm thu thập và metadata phục vụ lọc, loại trùng hoặc xuất CSV/Excel.
media_items	Định danh nội dung, URL, đường dẫn tệp, trạng thái và tác vụ tạo ra tệp.


Khi nhập tài khoản hàng loạt, Desktop phân tích và cho xem trước ánh xạ cột, báo riêng các dòng mơ hồ hoặc trùng ID, rồi kiểm tra max_accounts trong transaction ghi. Các giá trị như PASS, 2fa, PASSMAIL, OAUTH2, MKP và session được giữ trong kho bí mật bảo vệ bằng Windows. SQLite lưu secret_ref. Bản xuất thường chỉ chứa metadata. Xuất kèm bí mật là lựa chọn riêng và tạo tệp được mã hóa.

Khi đổi sang gói thấp hơn, Desktop giữ dữ liệu đã nhập, khóa việc nạp thêm khi vượt max_accounts và yêu cầu chọn lại nhóm tài khoản được phép chạy trong giới hạn. Bộ điều phối giảm số worker xuống max_workers mới. Vì dữ liệu tài khoản và tiến trình nằm trên máy khách, quota này do ứng dụng thực thi trên từng máy. Muốn bán gói có quota dùng chung giữa mọi thiết bị cần theo dõi tài khoản và slot tác vụ tập trung trên Server.
3. Sequence Flow giữa Desktop và Backend
```mermaid
sequenceDiagram
    participant D as Desktop App
    participant A as FastAPI
    participant P as PostgreSQL

    D->>A: POST /api/v1/desktop/auth/login
    A->>P: Xác thực user, kiểm tra thuê bao và giữ slot thiết bị
    alt Được cấp quyền
        A->>P: Tạo session, cấp thời hạn chạy và ghi audit
        A-->>D: JWT + refresh token + gói, quota, tính năng, thời hạn chạy
        D->>D: Áp dụng giới hạn và cho phép khởi chạy tác vụ
        loop Mỗi 5 phút
            D->>A: POST /api/v1/desktop/heartbeat
            A->>P: Kiểm tra phiên, user, thiết bị và thuê bao hiện tại
            alt Còn quyền
                A->>P: Cập nhật last_seen_at và thời hạn chạy
                A-->>D: 200 + quyền hiện tại và thời hạn chạy mới
                D->>D: Áp dụng quota mới nếu có
            else Đã mất quyền
                A-->>D: 401 hoặc 403 + mã lỗi
                D->>D: Khóa tạo tác vụ, dừng worker, về màn hình đăng nhập
            end
        end
    else Bị từ chối
        A-->>D: Mã lỗi đăng nhập, thuê bao hoặc giới hạn thiết bị
    end
```
Endpoint	Hành vi
POST /api/v1/desktop/auth/login	Nhận username/email, mật khẩu, HWID, tên thiết bị và phiên bản app. Trả JWT có sub, sid, exp, refresh token và quyền sử dụng hiện tại.
POST /api/v1/desktop/auth/refresh	Kiểm tra phiên, thiết bị, auth_version và thuê bao trước khi xoay refresh token và cấp access JWT mới. Desktop tuần tự hóa refresh để tránh hai yêu cầu dùng cùng một token.
POST /api/v1/desktop/heartbeat	Tra phiên bằng sid, xác minh quyền hiện tại và trả plan_code, subscription_expires_at, max_accounts, max_workers, features, server_time và lease_expires_at.
POST /api/v1/desktop/auth/logout	Thu hồi phiên hiện tại. Desktop dừng tác vụ và xóa token cục bộ ngay cả khi yêu cầu logout gặp lỗi mạng.


Desktop xử lý INVALID_CREDENTIALS khi đăng nhập và DEVICE_LIMIT_REACHED khi hết slot thiết bị. Trong phiên đang chạy, ACCOUNT_LOCKED, SUBSCRIPTION_EXPIRED, DEVICE_REVOKED và SESSION_REVOKED đều kích hoạt dừng ngay. Khi chỉ access JWT hết hạn, Desktop thử refresh rồi gửi lại heartbeat. Nếu mất mạng hoặc server lỗi tạm thời, Desktop thử lại trong thời gian quyền chạy còn hiệu lực và tự dừng khi hết thời hạn. Desktop tính thời gian còn lại từ phản hồi của server và theo dõi bằng đồng hồ đơn điệu của tiến trình.

Độ trễ của kill-switch phụ thuộc vào lần Desktop liên hệ kế tiếp. Với chu kỳ 5 phút, lệnh khóa được phát hiện trong tối đa khoảng 5 phút khi kết nối bình thường. Nếu mất kết nối, quyền chạy hết hạn tối đa 6 phút kể từ lần xác nhận gần nhất. Desktop bắt đầu hủy tác vụ ngay khi mất quyền. Một thao tác đã được dịch vụ bên ngoài tiếp nhận trước đó có thể vẫn hoàn tất.

Sau khi bạn duyệt thiết kế, phần Backend đầu tiên sẽ gồm migration PostgreSQL, xác thực và phiên thiết bị, quản lý thuê bao, heartbeat, rồi các API quản trị. Ba quyết định ảnh hưởng trực tiếp đến phần triển khai là quota theo máy hay theo toàn tài khoản, từ chối hay thay máy khi đủ slot, và độ trễ thu hồi quyền chạy chấp nhận được.