# Báo cáo cá nhân Day18 Track3

## Thông tin và tái hiện

- Hồ Trọng Nghĩa · MSSV 2A202603720.
- Commit code kiểm chứng `c8be8ff1d281de5068f81e8a839298149d00248c`. [Repository](https://github.com/Youngboy1609/K5-L3B-Track3-Day18-HoTrongNghia-2A202603729-MemorySystems4Agent)
- Môi trường kiểm chứng Windows, Python 3.11.9. Cài dependency offline với `python -m pip install -r lab/config/requirements.txt`.

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
python -B lab/tools/check_frozen.py
python -B lab/tools/test_lab.py -q -p no:cacheprovider
python -B lab/src/benchmark.py --compare-compaction
python -B lab/src/benchmark.py --compare-compaction
```

## CP1–CP3 · Thiết kế bộ nhớ

- **Lịch sử ngắn hạn.** Cả hai agent dùng cặp `(user_id, thread_id)` làm khóa lịch sử. Baseline truy xuất fact từ lượt user trong thread hiện tại. Hai user có thể dùng cùng tên thread mà vẫn có lịch sử riêng. Các counter cấp sẵn nhận tên thread, nên trong trường hợp trùng tên chúng cộng số liệu của các thread tương ứng.
- **Hồ sơ bền vững.** Advanced cập nhật các dòng fact trong `User.md` UTF-8 và đọc lại hồ sơ khi tạo instance mới. Tên thư mục dùng chữ thường an toàn hoặc mã hex của ID gốc. Kho hồ sơ từ chối đường dẫn nguy hiểm và ghi bằng file tạm rồi thay thế. Mẫu trích xuất lấy nơi ở và nghề đang được khẳng định, bỏ qua câu hỏi, phủ định và câu đùa trong các ca kiểm tra.
- **Compact.** Khi context vượt ngưỡng và có message cũ để nén, Advanced giữ nguyên recent messages. Summary kế thừa fact theo trường và dành chỗ còn lại cho đoạn trích ngắn. Ngân sách summary bằng một phần ba ngưỡng compact, tối đa 128 token ước lượng. Từng lượt tính hồ sơ hiện hành, summary, lịch sử gần nhất và message hiện tại đúng một lần. [Kho nhớ](../../lab/src/memory_store.py) · [Agent Advanced](../../lab/src/agent_advanced.py)

## CP4 · Benchmark offline

Standard có 101 lượt hội thoại và 14 câu recall. Stress có 16 lượt và 3 câu recall. Mỗi câu recall dùng một thread mới ngay sau hội thoại tương ứng. Cả hai agent nhận cùng đầu vào. Mỗi cấu hình chạy với state tạm sạch.

### Standard

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---|---|---|---|---|---|
| Baseline | 2740 | 11731 | 0.00 | 0.00 | 0 | 0 |
| Advanced | 2768 | 18853 | 1.00 | 5.00 | 438 | 0 |

### Long-Context Stress

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---|---|---|---|---|---|
| Baseline | 2641 | 21456 | 0.00 | 0.00 | 0 | 0 |
| Advanced | 2681 | 10995 | 1.00 | 5.00 | 508 | 7 |
| Advanced (compact disabled) | 2681 | 23183 | 1.00 | 5.00 | 508 | 0 |

Ước lượng token lấy số ký tự sau khi bỏ khoảng trắng ở hai đầu, chia bốn rồi làm tròn lên. `Agent tokens only` cộng message user và assistant mới, gồm lượt recall. `Prompt tokens processed` tính toàn bộ context mỗi lượt. `Memory growth` lấy số byte hồ sơ sau trừ trước. Recall so khớp NFC và casefold, chấm 1 khi khớp đủ chuỗi, 0,5 khi khớp một phần và 0 khi không khớp. Quality là trung bình của `5 × recall` theo câu hỏi. Công thức quality đo mức khớp chuỗi, nên có thể bỏ sót cách diễn đạt tương đương hoặc câu chứa cả fact đúng và fact sai. [Giao thức và phép đo](../../docs/contracts.md)

Trong Standard, Advanced dùng **18.853** token prompt so với **11.731** của Baseline vì nạp thêm hồ sơ. Trong Stress, cùng Advanced và cùng dữ liệu, bật compact giảm từ **23.183** xuống **10.995** token prompt, tương đương **52,6%**. Cả hai cấu hình Advanced đều recall đủ **3/3** câu. Mức **14/14** của Standard phản ánh kết quả trên bộ đề công khai. Parser vẫn phụ thuộc cách diễn đạt và summary có thể bỏ sót chi tiết ngoài hồ sơ. Hai lần chạy với state sạch cho output giống nhau. [Log benchmark](../../lab/results/benchmark.txt)

## CP5 · Kiểm chứng và lỗi đã sửa

Toàn bộ suite có **56 test pass** gồm 20 ca hạ tầng, 27 autograder và 9 ca cá nhân. Checker khớp **39/39** file khóa. Bốn test cá nhân chính kiểm tra CRUD, kích hoạt compact, recall sau khi tạo lại instance và so sánh prompt ở thread dài. Các ca bổ sung kiểm tra user dùng cùng tên thread, ngân sách summary sau nhiều lần nén và recall nhiều trường với địa danh ngoài danh sách gợi ý.

Hai lỗi tái hiện được trong quá trình phát triển là lịch sử Baseline dùng chung khi hai user đặt cùng tên thread, và compact cũ đưa nguyên summary trước vào lần nén tiếp theo. Ca thử 25 lượt làm summary cũ tăng đến hơn 2.500 token. Các ca hồi quy bắt được cả hai lỗi trước khi sửa rồi pass với khóa lịch sử theo cặp và summary có giới hạn. [Test cá nhân](../../lab/tests/student/test_agents.py) · [Log autograder](../../lab/results/pytest-core.txt) · [Log test cá nhân](../../lab/results/pytest-student.txt)

## Bonus và tự đánh giá

- **B1 · Confidence threshold.** Câu có dấu hiệu bất định được chấm confidence 0,40 và câu khẳng định được chấm 0,95 theo heuristic. Test dùng cùng câu mơ hồ ở ngưỡng 0,70 và 0,30 để kiểm tra thay đổi trong hồ sơ.
- **B2 · Memory decay.** `MEMORY_DECAY_DAYS` áp dụng cho mối quan tâm, đồ ăn và đồ uống khi đặt số ngày dương. Test với đồng hồ cố định đối chiếu decay tắt, fact trước hạn, fact quá hạn và xác nhận lại đúng giá trị cũ. Một sở thích vẫn còn đúng có thể tạm vắng mặt nếu chưa được xác nhận lại.
- **B3 · Live.** Bốn lời gọi OpenAI `gpt-4o-mini` dùng cùng ca giả lập đã chạy offline. Baseline đạt recall 0,00 và Advanced đạt 1,00 ở cả hai chế độ. Advanced đọc lại hồ sơ sau khi tạo instance mới và đổi thread. Provider báo **224 token input** và **105 token output**. Chi phí ước tính **0,0000966 USD** theo giá input thường 0,15 USD và output 0,60 USD trên một triệu token. Ca thử có thể lệ thuộc vào model, trạng thái provider và độ trễ. Dữ liệu gửi đi trong lượt này là hồ sơ giả lập. [Log bonus](../../lab/results/bonus.txt) · [Giá GPT-4o mini](https://developers.openai.com/api/docs/models/gpt-4o-mini#pricing)

Để tái hiện B3, cài dependency trong `lab/config/requirements-live.txt`, cấu hình provider theo `lab/config/env.example`, rồi chạy trong PowerShell đã cấu hình credential.

```powershell
$env:LAB_FORCE_OFFLINE = '0'
python -B lab/src/benchmark.py --live-smoke
```

| Nhóm tiêu chí | Mức tự đánh giá theo bằng chứng |
|---|---:|
| C1–C3 · Estimator, hồ sơ và compact | 30/30 |
| C4 · Baseline và counter | 10/10 |
| C5 · Persistent recall qua phiên | 15/15 |
| C6 · Đính chính, nhiễu và tách user | 7/10 |
| C7–C8 · Chỉ số và giao thức benchmark | 20/20 |
| C9–C10 · Test cá nhân, báo cáo và log | 15/15 |
| **Core** | **97/100** |
| B1 · Confidence threshold | 2/3 |
| B2 · Memory decay | 3/3 |
| B3 · Live mode | 4/4 |
| **Bonus B1–B3** | **9/10** |

Trong các ca kiểm tra bổ sung ngoài dataset, C6 trừ 3 điểm vì câu hỏi xác nhận thiếu dấu hỏi và thông tin nơi đi họp có thể ghi đè nơi ở. Agent cũng giữ nơi ở cũ khi user phủ định mà chưa cung cấp nơi ở mới. B1 trừ 1 điểm vì confidence được tính cho cả tin nhắn, nên một câu mơ hồ có thể làm mất fact được khẳng định rõ trong câu khác của cùng tin nhắn.

Điểm chính thức và cách quy đổi bonus do lớp xác nhận. [Rubric](../../docs/RUBRIC.md)

## Sử dụng AI và tài liệu

Codex hỗ trợ đọc đề, triển khai và sửa code, viết test, chạy benchmark và tổng hợp báo cáo từ log. Tài liệu chính là checkpoint, hợp đồng phép đo, rubric của đề và trang giá chính thức của provider. [Checkpoints](../../docs/CHECKPOINTS.md) · [Hợp đồng](../../docs/contracts.md)
