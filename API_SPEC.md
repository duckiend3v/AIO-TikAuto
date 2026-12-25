Hợp đồng API v1 cho AIO-TikAuto
Dùng một hợp đồng OpenAPI chung cho FastAPI, Web Admin và Desktop App. Các đường dẫn, kiểu dữ liệu và ví dụ dưới đây là bản để duyệt trước khi code giao diện. Khi triển khai Backend, lưu hợp đồng đã duyệt tại backend/openapi/v1.yaml, rồi dùng nó để tạo kiểu dữ liệu TypeScript, tạo hoặc kiểm tra model Python và kiểm thử phản hồi thực tế của FastAPI.

Bản v1 giữ các mặc định đã đề xuất: quota theo từng máy, từ chối thiết bị mới khi hết slot, heartbeat mỗi 300 giây và quyền chạy tối đa 360 giây kể từ lần xác nhận gần nhất.

1. Quy ước dùng chung
   Thành phần	Quy ước v1
   Base URL	/api/v1. Các đường dẫn bên dưới tính từ prefix này.
   Kiểu dữ liệu	ID là chuỗi UUID. Thời điểm là chuỗi RFC 3339 theo UTC, ví dụ 2026-12-21T09:00:00Z. Quota là số nguyên. Cờ tính năng là boolean.
   Response thành công	Trả object trực tiếp. Danh sách trả { "items": [], "next_cursor": null }. Nếu còn trang sau, next_cursor là chuỗi opaque. 204 có body rỗng.
   Response lỗi	Mọi lỗi API dùng { "error": { "code", "message", "details" } }. Client xử lý theo code. message dùng để hiển thị.
   Desktop	Gửi Authorization: Bearer <access_token> ở heartbeat và logout. Login và refresh nhận thông tin xác thực trong JSON body.
   Web Admin	Gửi Authorization: Bearer <access_token> với JWT có scope admin.
   Trường tùy chọn	Trong PATCH, trường bị bỏ qua giữ giá trị hiện tại. OpenAPI khai báo rõ trường nào nhận null.
2. API cho Desktop App
   Method	Endpoint	Thành công	Mục đích
   POST	/desktop/auth/login	200	Xác thực, đăng ký hoặc nhận diện thiết bị, cấp phiên và quyền chạy
   POST	/desktop/auth/refresh	200	Kiểm tra phiên và xoay cặp token
   POST	/desktop/heartbeat	200	Kiểm tra quyền hiện tại, cập nhật online và gia hạn quyền chạy
   POST	/desktop/auth/logout	204	Thu hồi phiên hiện tại

Đăng nhập
Request
{
  "identifier": "khach@example.com",
  "password": "<password></password>",
  "device": {
    "hwid": "<hardware-id></hardware>",
    "label": "DESKTOP-KIEN"
  },
  "app_version": "1.0.0"
}
Response 200
{
  "user": {
    "id": "7ea188a8-6611-4fee-bcd2-a081fe8156e6",
    "username": "khach01",
    "email": "khach@example.com"
  },
  "device_id": "a6eb5d56-94b5-4f15-8dd6-771f43fc877f",
  "tokens": {
    "access_token": "<jwt></jwt>",
    "refresh_token": "<opaque-token></opaque>",
    "token_type": "Bearer",
    "expires_in": 900
  },
  "entitlements": {
    "plan_code": "basic",
    "subscription_expires_at": "2026-12-21T09:00:00Z",
    "max_devices": 1,
    "max_accounts": 20,
    "max_workers": 3,
    "features": {
      "account_import": true,
      "content_posting": false,
      "media_export": true
    }
  },
  "heartbeat_interval_seconds": 300,
  "server_time": "2026-11-21T09:00:00Z",
  "lease_expires_at": "2026-11-21T09:06:00Z"
}
Login và heartbeat dùng chung schema Entitlements. features là map mã tính năng sang boolean. Với một tính năng Desktop đã biết, khóa bị thiếu được hiểu là false. Desktop chỉ chuyển sang màn hình làm việc sau khi nhận phiên và quyền chạy hợp lệ.
Heartbeat
Request có bearer token, body rỗng. Backend lấy user, phiên và thiết bị từ token cùng bản ghi phiên.

Response 200 minh họa trường hợp khách vừa được đổi gói.
{
  "entitlements": {
    "plan_code": "pro",
    "subscription_expires_at": "2026-12-21T09:00:00Z",
    "max_devices": 2,
    "max_accounts": 100,
    "max_workers": 8,
    "features": {
      "account_import": true,
      "content_posting": true,
      "media_export": true
    }
  },
  "heartbeat_interval_seconds": 300,
  "server_time": "2026-11-21T09:05:00Z",
  "lease_expires_at": "2026-11-21T09:11:00Z"
}
Desktop áp dụng quota ngay khi nhận phản hồi. Backend đặt lease_expires_at tại thời điểm sớm nhất trong ba mốc: server_time + 360 giây, hạn thuê bao và hạn phiên. Desktop theo dõi thời gian còn lại bằng đồng hồ đơn điệu. Nếu mất kết nối, app thử lại khi quyền chạy còn hiệu lực và tự dừng worker khi hết hạn.
Refresh
Request
{
  "refresh_token": "<current-opaque-token></current>"
}
Response 200
{
  "tokens": {
    "access_token": "<new-jwt></new>",
    "refresh_token": "<new-opaque-token></new>",
    "token_type": "Bearer",
    "expires_in": 900
  }
}
Desktop ghi đè cả cặp token và chỉ chạy một yêu cầu refresh tại một thời điểm. Nếu refresh thành công, Desktop gửi lại heartbeat để nhận thời hạn chạy mới. Logout gửi bearer token, body rỗng và nhận 204. Desktop dừng worker và xóa token cục bộ kể cả khi yêu cầu logout gặp lỗi mạng.
Lỗi Desktop cần xử lý
HTTP	error.code	Hành vi Desktop
401	INVALID_CREDENTIALS	Giữ màn hình đăng nhập và báo sai thông tin xác thực.
401	ACCESS_TOKEN_EXPIRED	Refresh một lần rồi gửi lại yêu cầu ban đầu.
401	REFRESH_TOKEN_INVALID, SESSION_REVOKED	Dừng worker, xóa token và về màn hình đăng nhập. Đổi mật khẩu thu hồi phiên cũ.
403	ACCOUNT_LOCKED, SUBSCRIPTION_EXPIRED, SUBSCRIPTION_INACTIVE, DEVICE_REVOKED	Dừng worker, xóa token và về màn hình đăng nhập. Khi lỗi xảy ra ở login, hiển thị lý do trên màn hình đăng nhập.
409	DEVICE_LIMIT_REACHED	Giữ màn hình đăng nhập và hiển thị giới hạn thiết bị.
429	RATE_LIMITED	Thử lại theo Retry-After nếu còn trong thời hạn quyền chạy.
503	SERVICE_UNAVAILABLE	Thử lại trong thời hạn quyền chạy. Lỗi mạng được xử lý theo cùng quy tắc.

Ví dụ 409
{
  "error": {
    "code": "DEVICE_LIMIT_REACHED",
    "message": "Tài khoản đã đạt giới hạn thiết bị.",
    "details": {
      "max_devices": 1,
      "registered_devices": 1
    }
  }
}

## 3. API cho Web Admin

Bước 2.1 dùng JWT Bearer với `scope="admin"`. Sau đăng nhập, gửi `Authorization: Bearer <access_token>` đến các endpoint quản trị. Khi token hết hạn, đăng nhập lại. JWT Desktop và JWT Admin chỉ dùng được trong phạm vi tương ứng.

Các đường dẫn dưới đây dùng prefix chung `/api/v1`.

| Method | Endpoint                                | Thành công | Request → Response                                                                      |
| ------ | --------------------------------------- | -----------: | ---------------------------------------------------------------------------------------- |
| POST   | `/admin/auth/login`                   |          200 | `AdminLoginRequest` → `AdminLoginResponse`                                          |
| GET    | `/admin/customers`                    |          200 | `q`, `status`, `online`, `cursor`, `limit` → trang `CustomerResponse`       |
| POST   | `/admin/customers`                    |          201 | `CustomerCreate` → `CustomerResponse`                                               |
| PATCH  | `/admin/customers/{id}`               |          200 | `CustomerPatch` → `CustomerResponse`                                                |
| POST   | `/admin/customers/{id}/subscriptions` |          200 | `SubscriptionRequest` → `SubscriptionResponse`                                      |
| GET    | `/admin/plans`                        |          200 | `cursor`, `limit` → trang `PlanResponse`                                          |
| POST   | `/admin/plans`                        |          201 | `PlanCreate` → `PlanResponse`                                                       |
| PATCH  | `/admin/plans/{id}`                   |          200 | `PlanPatch` → `PlanResponse`                                                        |
| GET    | `/admin/devices`                      |          200 | `user_id`, `status`, `cursor`, `limit` → trang `DeviceResponse`               |
| POST   | `/admin/devices/{id}/reset`           |          200 | `ResetDeviceRequest` tùy chọn → `ResetDeviceResponse`                             |
| GET    | `/admin/activity-logs`                |          200 | `subject_user_id`, `event_type`, `cursor`, `limit` → trang `ActivityResponse` |

Danh sách trả `{"items": [], "next_cursor": null}`. `limit` từ 1 đến 100, mặc định 50. Khi có trang tiếp theo, lấy nguyên giá trị chuỗi `next_cursor` gửi vào `cursor` và giữ nguyên bộ lọc. Danh sách sắp xếp theo thời điểm tạo mới nhất trước. Với PATCH, bỏ qua trường muốn giữ nguyên.

### Đăng nhập Admin

**Request**

```json
{
  "identifier": "admin",
  "password": "<password>"
}
```

**Response 200**

```json
{
  "admin": {
    "id": "dc80f537-03a0-4530-a0ca-a7dfc37cf811",
    "username": "admin",
    "role": "admin"
  },
  "access_token": "<admin-jwt>",
  "token_type": "Bearer",
  "expires_in": 900
}
```

### Tạo và cập nhật khách hàng

**Request POST**. Có thể bỏ qua `subscription` để gán gói sau.

```json
{
  "username": "khach01",
  "email": "khach@example.com",
  "password": "<initial-password>",
  "subscription": {
    "plan_code": "BASIC",
    "expires_at": "2027-01-21T09:00:00Z"
  }
}
```

**Response 201**. PATCH trả cùng kiểu với mã 200.

```json
{
  "id": "7ea188a8-6611-4fee-bcd2-a081fe8156e6",
  "username": "khach01",
  "email": "khach@example.com",
  "status": "active",
  "is_online": false,
  "last_seen_at": null,
  "subscription": {
    "id": "07d55c97-8ac0-4cb9-970c-f22d85471529",
    "plan_code": "BASIC",
    "starts_at": "2026-11-21T09:00:00Z",
    "expires_at": "2027-01-21T09:00:00Z",
    "status": "active"
  },
  "created_at": "2026-11-21T09:00:00Z"
}
```

Khóa bằng `{"status": "locked"}`, mở khóa bằng `{"status": "active"}` và đổi mật khẩu bằng `{"new_password": "<new-password>"}`. Có thể gửi hai trường cùng lúc. Khóa hoặc đổi mật khẩu tăng `auth_version` và thu hồi các phiên Desktop trong cùng transaction. `is_online` đúng khi tồn tại phiên chưa bị thu hồi với `lease_expires_at` lớn hơn thời điểm kiểm tra. `subscription` và `last_seen_at` có thể là `null`.

### Gia hạn hoặc đổi gói

**Request POST**

```json
{
  "plan_code": "PRO",
  "expires_at": "2027-02-21T09:00:00Z"
}
```

**Response 200**

```json
{
  "id": "bd5ffdbc-84d4-4bfd-833b-f2a2d48458ea",
  "plan_code": "PRO",
  "starts_at": "2026-11-21T09:05:00Z",
  "expires_at": "2027-02-21T09:00:00Z",
  "status": "active"
}
```

Gửi mã gói hiện tại để cập nhật hạn tuyệt đối. Gửi mã khác để kết thúc thuê bao cũ và tạo thuê bao mới. Khi thiết bị vượt quota sau thay đổi, Backend giữ các thiết bị đăng ký gần đây nhất và thu hồi các thiết bị cùng phiên vượt giới hạn. Trạng thái thuê bao có thể là `active`, `expired`, `scheduled` hoặc `inactive`.

### Quản lý gói cước

**Request POST**

```json
{
  "code": "TEAM",
  "name": "Team",
  "max_devices": 3,
  "max_accounts": 150,
  "max_workers": 10,
  "device_limit_policy": "reject_new",
  "feature_flags": {
    "account_import": true,
    "media_export": true
  },
  "is_active": true
}
```

**Response 201** và phần tử của danh sách

```json
{
  "id": "df8b7610-e010-49b3-9929-8722214af31b",
  "code": "TEAM",
  "name": "Team",
  "max_devices": 3,
  "max_accounts": 150,
  "max_workers": 10,
  "device_limit_policy": "reject_new",
  "feature_flags": {
    "account_import": true,
    "media_export": true
  },
  "is_active": true,
  "created_at": "2026-11-21T09:00:00Z"
}
```

PATCH nhận các trường của request POST, ví dụ `{"max_devices": 1}`, và trả cùng kiểu với mã 200. Khi giảm giới hạn gói, Backend áp dụng giới hạn mới cho các thuê bao đang gắn gói. Khi cập nhật `feature_flags`, gửi toàn bộ map mong muốn. Các chính sách thiết bị được hỗ trợ là `reject_new` và `replace_oldest`.

### Danh sách và reset thiết bị

**Phần tử danh sách**

```json
{
  "id": "a6eb5d56-94b5-4f15-8dd6-771f43fc877f",
  "user_id": "7ea188a8-6611-4fee-bcd2-a081fe8156e6",
  "label": "DESKTOP-KIEN",
  "status": "registered",
  "is_online": true,
  "registered_at": "2026-11-21T09:00:00Z",
  "last_seen_at": "2026-11-21T09:05:00Z",
  "revoked_at": null
}
```

**Request reset tùy chọn**: `{"reason": "Khách đổi máy"}`.

**Response 200**: `{"revoked_devices": 1, "revoked_sessions": 1}`. Gửi lại sau khi thiết bị và phiên đã bị thu hồi sẽ trả cả hai giá trị bằng 0.

### Nhật ký và lỗi

**Phần tử nhật ký**

```json
{
  "id": "47ac0430-ce6f-4495-b4f2-5064ec0a7bd5",
  "actor_user_id": "dc80f537-03a0-4530-a0ca-a7dfc37cf811",
  "subject_user_id": "7ea188a8-6611-4fee-bcd2-a081fe8156e6",
  "device_id": null,
  "session_id": null,
  "event_type": "admin.customer_locked",
  "result": "success",
  "reason_code": null,
  "metadata": {"revoked_sessions": 1},
  "created_at": "2026-11-21T09:06:00Z"
}
```

Lỗi dùng envelope `{"error": {"code": "...", "message": "...", "details": {}}}`. Client xử lý theo `code`.

| HTTP | Mã                                                                        |
| ---- | -------------------------------------------------------------------------- |
| 401  | `INVALID_CREDENTIALS`, `ADMIN_TOKEN_INVALID`, `ACCESS_TOKEN_EXPIRED` |
| 403  | `ACCOUNT_LOCKED`, `ADMIN_REQUIRED`                                     |
| 404  | `CUSTOMER_NOT_FOUND`, `PLAN_NOT_FOUND`, `DEVICE_NOT_FOUND`           |
| 409  | `CUSTOMER_ALREADY_EXISTS`, `PLAN_ALREADY_EXISTS`, `PLAN_INACTIVE`    |
| 422  | `INVALID_EXPIRY`, `INVALID_CURSOR`, `VALIDATION_ERROR`               |

4. Điều kiện để bắt đầu code giao diện

- FastAPI dùng chung các schema Entitlements, Subscription, Customer và ApiError ở mọi endpoint liên quan. Lỗi xác thực và lỗi validation mặc định của FastAPI cũng được chuyển về ApiError.
- CI so sánh OpenAPI do FastAPI xuất với bản đã duyệt. Đổi tên trường, đổi kiểu, đổi trạng thái HTTP hoặc thêm trường bắt buộc phải được phát hiện trước khi merge.
- Kiểm thử hợp đồng chạy qua API thật cho các luồng có tác động trực tiếp đến cả hai client: login → heartbeat, khóa hoặc đổi mật khẩu → dừng worker, reset thiết bị → đăng nhập máy mới, và đổi gói → nhận quota mới qua heartbeat.
