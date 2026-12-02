# Offboarding Gatekeeper Lite

## Tiếng Việt

Repo chứa API serverless quản lý checklist nghỉ việc và nội dung Workshop song ngữ. Workshop giải thích đúng phạm vi hiện có: hệ thống ghi nhận công việc, không tự động khóa tài khoản hay thu hồi quyền.

Các trang workshop nằm trong [`content/5-Workshop`](content/5-Workshop/_index.vi.md). Đây là nội dung chương Workshop, chưa phải website FCAJ đã dựng hoặc đã xuất bản. Hãy chép chương này vào bản FCAJ template được yêu cầu và kiểm tra navigation sau khi dựng site.

- [Tổng quan workshop](content/5-Workshop/_index.vi.md)
- [Workshop overview (English)](content/5-Workshop/_index.md)

**Trạng thái:** bản nháp tài liệu. Những chỗ `[CẦN ĐIỀN]` yêu cầu kết quả hoặc bằng chứng thật từ lần triển khai của sinh viên. Chưa có ảnh kiến trúc do sinh viên tự vẽ, cost estimate đã lưu, URL/video demo hoặc kết quả AWS triển khai trong repo.

Khi đưa nội dung vào FCAJ site, lưu ảnh trong `static/images/5-Workshop/evidence/` rồi chèn vào trang phù hợp, ví dụ `![Stack triển khai thành công](/images/5-Workshop/evidence/03-stack-created.png)`. Đặt tên ảnh theo số thứ tự và nội dung để dễ đối chiếu checklist. Chỉ chụp dữ liệu giả; che JWT, mật khẩu, access key, email/tên thật và thông tin tài khoản trước khi gửi hoặc xuất bản báo cáo. Ảnh màn hình không thay thế video demo hoặc demo trực tiếp.

## English

This repository contains a serverless API for an employee departure checklist and bilingual Workshop content. The workshop describes the implemented scope accurately: the system records tasks; it does not automatically disable accounts or revoke access.

Workshop pages are under [`content/5-Workshop`](content/5-Workshop/_index.md). They are chapter content, not a built or published FCAJ website. Copy the chapter into the required FCAJ template and verify the site navigation after building it.

- [Workshop overview](content/5-Workshop/_index.md)
- [Tổng quan workshop (Tiếng Việt)](content/5-Workshop/_index.vi.md)

**Status:** documentation draft. `[TO COMPLETE]` fields require real results or evidence from the student's own deployment. The repository does not yet contain a student-drawn architecture diagram, a saved cost estimate, a demo URL/video, or AWS deployment results.

When moving these pages into the FCAJ site, save screenshots under `static/images/5-Workshop/evidence/` and embed them in the relevant page, for example `![Successful deployment](/images/5-Workshop/evidence/03-stack-created.png)`. Number filenames and describe their contents so they match the evidence checklist. Use synthetic data only; redact JWTs, passwords, access keys, real names/emails, and account identifiers before sharing or publishing. Screenshots do not replace a live or recorded product demo.
