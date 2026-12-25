# Video Studio

App desktop (Python + PySide6 + FFmpeg) dựng video ngắn giới thiệu sản phẩm từ **footage của bạn** hoặc footage có giấy phép.

## Tính năng (v0.3)

- Nhập nhiều video hoặc cả thư mục.
- Cắt ghép tự động: chọn đoạn dài ngẫu nhiên trong khoảng min/max, xáo trộn thứ tự, ghép thành video 9:16, 16:9 hoặc 1:1 (cắt lấp đầy khung hoặc thêm viền).
- Tiêu đề sản phẩm và phụ đề tiếng Việt (vẽ bằng libass, chỉnh font, cỡ chữ, màu, vị trí); bật **Tô màu từ đang đọc** (tab Chữ & Phụ đề) thì từ đang được đọc đổi màu và to lên một chút như phụ đề Shorts. Cần mốc thời gian từng từ nên dùng được với Edge TTS, giọng offline và Whisper; phụ đề từ file `.srt` đã sửa hiện bình thường. Bật **Nền mờ sau chữ** để có hộp tối mờ sau mỗi dòng phụ đề (chỉnh độ đậm), đọc rõ cả khi chữ nằm đè lên nhân vật ở khung dọc hay cảnh nhiều màu; bật **Dòng mới bật ra** để mỗi dòng phụ đề mới phóng nhanh từ nhỏ lên (khi đang tô từ thì dòng mới hiện dần). Đổi khung hình thì lề tiêu đề và phụ đề tự đổi theo (khung ngang: phụ đề sát đáy; khung dọc: chừa chỗ cho nút của Shorts), trừ khi bạn đã tự chỉnh lề; bản Shorts xuất kèm bản 16:9 cũng dùng lề khung dọc. Vế câu dài được chia thành các dòng phụ đề dài gần bằng nhau, không còn một từ đứng lẻ.
- Giọng đọc AI bằng Edge TTS (Hoài My, Nam Minh). Phụ đề lấy mốc thời gian từng từ của giọng đọc, độ dài video bám theo lời đọc. Lỗi mạng được thử lại và báo rõ ràng.
- **Giọng đọc offline** (không cần mạng), chạy trên máy bằng mô hình Piper qua sherpa-onnx. Có 9 giọng: **Ngọc Lan, Minh Anh, Thu Hà** (nữ miền Bắc), **Yến Nhi** (nữ miền Nam), **Quang Huy** (nam miền Bắc) và "Quang Huy giọng trầm"; **Mai** (nữ) cùng hai biến thể "Mai giọng trẻ con", "Mai giọng trầm". Các biến thể là giọng gốc đổi cao độ. Chọn ở tab Voice, trong cửa sổ Tạo nhân vật (bấm **Nghe thử** để nghe trước), trong `nhanvat.json` (vd. `"voice": "vi-VN-QuangHuyOffline"`; tên đầy đủ trong `video_studio/offline_tts.py`) hoặc khi hoá trang (`giọng nam offline`, `giọng nữ offline`, `giọng miền nam offline`, `giọng ông già offline`, `giọng trẻ con offline`, `giọng trầm offline`, `giọng offline`). `rate` và `pitch` dùng như với Edge TTS. Lần đầu dùng, app tải mô hình về `~/.video_studio/piper` (thanh tiến độ và nút Nghe thử hiện số MB đã tải; bấm Dừng thì huỷ tải, không để lại file dở): bộ 5 giọng khoảng 85 MB từ HuggingFace (CakeByVPBank, giấy phép MIT theo model card; model card ghi dữ liệu huấn luyện là giọng tổng hợp từ mô hình nhân bản giọng, không nói giọng gốc của ai), giọng Mai khoảng 67 MB từ GitHub (dữ liệu VAIS-1000, CC BY 4.0 theo model card). Nên tự kiểm tra lại giấy phép và ghi nguồn khi đăng video. Muốn cài cho máy không có mạng thì chép thư mục `~/.video_studio/piper` của một máy đã tải sang thư mục `piper` cạnh app. Mốc thời gian từng từ: chính xác ở dấu câu, các từ trong một vế chia theo độ dài chữ. Hai mô hình Piper tiếng Việt khác (vivos, 25hours) được huấn luyện không có dấu thanh nên đọc sai nhiều từ, vivos còn chỉ cho dùng phi thương mại, nên không đưa vào.
- Hoặc dùng file giọng tự thu (mp3, m4a, wav): độ dài video theo file, phụ đề chia đều lời thoại theo thời gian.
- Trộn âm thanh gốc, voice và nhạc nền với âm lượng riêng.
- **Hoạt hình theo cảnh** (tab Hoạt hình): viết kịch bản, mỗi đoạn là một cảnh gắn một ảnh (nhân vật/bối cảnh bạn tự vẽ hoặc có quyền dùng). App đọc lời từng cảnh, cho ảnh chuyển động (zoom, lia), mờ chuyển cảnh, thêm phụ đề, tiêu đề, nhạc nền.
- **Hội thoại nhiều nhân vật**: kịch bản dạng `Mèo: lời thoại`, mỗi nhân vật có giọng (giọng, tốc độ, cao độ), vị trí và khẩu hình riêng; ai nói thì miệng người đó cử động.
- **Tạo nhân vật ngay trong app** (nút "Tạo nhân vật…" ở tab Hoạt hình): người nét vẽ tay (bộ Notionists, CC0: 64 kiểu tóc, 25 kiểu áo, tay, kính, râu) hoặc con vật hoạt hình; tự tô màu, vẽ đủ 9 khẩu hình và mắt nhắm.
- Nhân vật chuyển động mềm như thạch (tắt được): phồng xẹp khi thở, vươn người theo lời nói, lắc lư nhẹ, nghiêng về phía người đang nói; nhảy thì bẹp khi chạm đất và vươn dài khi bay; đổi biểu cảm thì hoà dần thay vì đổi phắt. Slime dẻo hơn con vật; nhân vật nửa người co giãn rất ít.
- **Biểu cảm và động tác**: ghi `Mèo (vui): lời` trong kịch bản để đổi mặt và tư thế tay (vui, buồn, giận, ngạc nhiên), kèm động tác: vui nhảy, ngạc nhiên giật nảy, giận rung người, buồn chùng xuống. Người đang nghe liếc mắt nhìn người đang nói.
- **Tự đoán biểu cảm**: câu không ghi biểu cảm thì app đoán từ lời: "Hả?!", "Ơ...", "Trời ơi" → ngạc nhiên; "Hihi", "Tuyệt vời" → vui; "Huhu", "Xin lỗi" → buồn; "Hừ", "Bực quá", "!!!" → giận. Tắt được ở tab Hoạt hình.
- **Tự diễn theo lời**: khi bật chuyển động nhân vật, người nói tự gật đầu khi đồng ý ("Ừ", "Vâng", "Đúng rồi"), lắc đầu khi phủ định ("Không", "Chẳng", "Đừng"), nghiêng đầu nhún vai khi hỏi, đưa tay lên cằm khi suy nghĩ ("Hmm", "...", "để xem"), nhấn một nhịp ở từ trước dấu `!` hoặc viết HOA. Người nghe gật nhẹ cuối câu kể, nghiêng đầu khi nghe hỏi, giật mình khi bị quát. Tay xoay dần sang tư thế mới và mặt đổi trong một cái chớp mắt nên không bị giật.
- **Hoá trang theo kịch bản**: dòng `Ếch = slime xanh lá, mắt ếch, vương miện` tự tạo nhân vật đúng mô tả (màu, trang phục, mắt, giọng), hợp cho truyện cổ tích như Hoàng tử ếch.
- **Viết kịch bản từ ý tưởng** (tab Hoạt hình → "Viết kịch bản từ ý tưởng…"): gõ "Hoàng tử ếch, 1 phút" hoặc "Mèo và Chó đi câu cá, 2 phút", app viết sẵn kịch bản đúng cú pháp (dòng hoá trang, chương, nền, lời thoại có biểu cảm) để bạn sửa rồi bấm "Dùng kịch bản này". Chạy trên máy, không cần mạng hay API key. Có 4 truyện mẫu (Hoàng tử ếch, Thỏ và rùa, Cô bé quàng khăn đỏ, Cậu bé chăn cừu); ý tưởng khác được viết theo khung chung (mở đầu, gặp khó, cố gắng, thành công, bài học) với nhân vật lấy từ tên con vật hoặc tên riêng trong ý tưởng (không có thì lấy hai linh vật slime) và nền đoán theo ý tưởng ("bãi biển", "câu cá" → bên ao...). "Viết bản khác" đổi cách nói các câu. Độ dài được canh bằng cách thêm/bớt câu và cảnh phụ, ước tính theo số tiếng (khoảng 4,4 tiếng/giây, đo trên giọng offline), nên video thật có thể lệch vài giây; truyện mẫu dài tối đa khoảng 1 đến 2 phút, muốn dài hơn thì tự thêm lời. Đây là mẫu câu viết sẵn, không phải AI, nên lời khá đơn giản: nên đọc và sửa lại.
- **Bộ nền vẽ sẵn**: ghi `[nền: lâu đài]` ở đầu cảnh thay cho tên ảnh. Có 12 nền: 7 nền cổ tích (lâu đài, khu rừng, bên ao có giếng, làng quê, trong cung điện, bờ biển, đêm trăng) và 5 nền đời thường (lớp học, thành phố, công viên, phòng ngủ, phòng khách) cho truyện học đường, gia đình, đi chơi; vẽ đúng khung dọc hay ngang của video. Khi bật chuyển động nhân vật, nền còn có cảnh động: mây trôi, cánh hoa và lá bay, bụi nắng trong cung điện và trong phòng, đom đóm ban đêm, đốm sáng lấp lánh trên mặt nước.
- **Âm thanh theo cảnh** (tab Âm thanh, video hoạt hình): mỗi nền vẽ sẵn tự có tiếng nền hợp cảnh: khu rừng có chim hót và gió lùa lá, bên ao có nước róc rách, ếch kêu, bờ biển có sóng vỗ và hải âu, đêm trăng có dế kêu và cú gáy, lâu đài có gió và cờ bay, cung điện có tiếng phòng rộng và đài phun nước; lớp học, phòng ngủ, phòng khách có tiếng phòng yên tĩnh và đồng hồ tích tắc, thành phố có xe chạy qua, công viên có chim hót và đài phun nước. Khi bật chuyển động nhân vật, động tác có tiếng khớp đúng lúc: vui nhảy có tiếng "búp" bật lên và "bịch" chạm đất, ngạc nhiên có tiếng "boing", giận rung người có tiếng "rrr", buồn có hai nốt trượt xuống; tiếng lệch trái phải theo chỗ nhân vật đứng. Tiếng nền nhỏ hơn lời đọc nhiều và tự nhỏ thêm khi có lời. Ghi `[âm thanh: mưa]` trong cảnh để chọn tiếng khác (xem mục Kịch bản). Mọi tiếng đều do app tự tạo bằng code lúc dựng, không lấy file thu âm của ai, nên không cần giấy phép và không bị Content ID nhận nhầm là nhạc của người khác. Bật, tắt hay đổi âm lượng không phải dựng lại cảnh nào. Bấm **Nghe thử** cạnh ô âm lượng để nghe từng tiếng.
- **Nét vẽ mềm mịn**: nhân vật app tự vẽ được tô khối (sáng ở trên, tối dần ra mép), viền mảnh cùng tông màu, slime có bóng thạch và bóng đổ mờ, mắt có chiều sâu, vương miện bo tròn có đá quý. Nhân vật đã lưu trước đây giữ nguyên hình; mở lại trong cửa sổ Tạo nhân vật rồi lưu là có nét mới. Muốn nét cũ thì sửa `"style"` trong mục `tao_boi_app` của `nhanvat.json` thành `"classic"` (hoặc `"sticker"` cho kiểu hình dán) rồi mở lại và lưu nhân vật.
- **Đồ đội đầu, váy và tóc đung đưa**: vương miện, mũ, nơ, mầm lá nằm ở lớp riêng và đung đưa theo quán tính khi nhân vật lắc đầu, nghiêng người hay nhảy; váy xoè lắc theo đà và xoè ra khi chạm đất; lọn tóc gợn sóng lắc quanh gốc tóc. Mắt nét mềm mịn có tròng mắt viền, con ngươi, hai đốm sáng và kẻ mí; lòng miệng tô khối; tóc gợn sóng có sợi.
- **Linh vật chào mở đầu và kết thúc**: điền câu chào (vd. "Chào các bạn, mình là Mầm đây!") và câu kết (vd. "Nhớ bấm đăng ký kênh nhé!"), app tự thêm cảnh linh vật vui vẻ vẫy tay nói câu đó ở đầu và cuối video.
- **Logo và đoạn mở đầu, kết thúc của kênh** (tab Kênh): logo nhỏ ở góc suốt phần nội dung (chọn góc, cỡ, độ rõ; hiện dần lúc đầu và mờ dần lúc cuối, tắt được), thêm logo vào ảnh bìa; màn mở đầu tự tạo (logo hiện dần, tên kênh bật ra, tiếng "ting" nhẹ) hoặc video/ảnh mở đầu có sẵn của bạn; màn kết tự tạo (logo, tên kênh, lời nhắc, nút nhún nhẹ với chữ tuỳ chọn, mặc định "ĐĂNG KÝ", để trống thì không có nút) hoặc video/ảnh của bạn. Áp dụng cho cả video cắt ghép và hoạt hình, đúng khung dọc hay ngang. Lưu thành preset để mọi video trên kênh giống nhau. Tiêu đề, phụ đề, logo góc và nhạc nền chỉ có trong phần nội dung; file `.srt` và chương YouTube tự lùi theo độ dài màn mở đầu (màn mở đầu và cảnh linh vật chào ngắn hơn 10 giây nên được gộp vào chương đầu, vì YouTube cần mỗi chương dài từ 10 giây). Đặt cùng lúc với linh vật chào thì thứ tự là: màn mở đầu, linh vật chào, nội dung, linh vật chào kết, màn kết. Timeline XML cho Premiere/DaVinci chỉ gồm phần nội dung. Màn kết nên dài từ 5 giây nếu muốn gắn màn hình kết thúc của YouTube (theo hiểu biết hiện tại, nên kiểm tra lại trong YouTube Studio).
- **Máy quay cận người nói** (tab Hoạt hình → Máy quay): cảnh hội thoại cắt sang cận cảnh người đang nói, người nghe hiện trong ô nhỏ góc trên để thấy phản ứng; câu ngắn (tối đa 4 từ, vd. "Hả?!") hiện thành bong bóng lời thay cho phụ đề.
- **Linh vật slime**: loài "Slime" và 11 mẫu linh vật dựng sẵn trong cửa sổ Tạo nhân vật: Mầm, Bíp, Dâu, Vương, Cam, Ngọc, cùng 5 nhân vật đời thường là Bút (học sinh: mũ lưỡi trai, khăn quàng đỏ), Thầy Sồi (kính, cà vạt), Bếp Bông (mũ đầu bếp, tạp dề), Ngầu (kính râm, mũ lưỡi trai) và Tú (mũ tốt nghiệp).
- Ảnh bìa YouTube (thumbnail) tự tạo từ cảnh đầu: tiêu đề chữ to + nhân vật.
- Lưu đệm giọng đọc trong `~/.video_studio/tts_cache`: câu không đổi thì không gọi Edge TTS lại (preview nhanh hơn); các câu mới được tạo 4 câu cùng lúc.
- **Sửa cảnh nào dựng lại cảnh đó**: mỗi cảnh hoạt hình đã dựng được lưu trong `~/.video_studio/scene_cache`. Dựng lại sau khi sửa kịch bản thì cảnh không đổi được dùng lại, chỉ cảnh có lời, ảnh, nhân vật hoặc giọng thay đổi mới dựng lại; đổi tiêu đề, phụ đề, nhạc nền cũng không phải dựng lại cảnh nào. Đổi cài đặt khung hình, chuyển động, cỡ nhân vật, hoặc chèn/xoá một cảnh (các cảnh phía sau đổi vị trí) thì những cảnh bị ảnh hưởng dựng lại. Bật hay tắt câu chào của linh vật không tính là chèn cảnh: các cảnh của truyện vẫn được dùng lại. Bản cập nhật app mới cũng dựng lại từ đầu. Bộ đệm tự dọn cảnh dùng lâu nhất khi quá 2 GB; xoá thư mục đó lúc nào cũng được.
- Cân bằng âm lượng cả video (EBU R128, `loudnorm` 2 lượt) về mức mục tiêu, mặc định -14 LUFS; chỉnh hoặc tắt ở tab Âm thanh.
- Trước khi dựng hoạt hình, app báo những dòng `Tên: lời` có tên không khớp nhân vật nào (thường do gõ sai) và hỏi có tiếp tục không.
- Tự hạ nhạc nền khi có lời đọc; xuất kèm file phụ đề `.srt` để tải lên YouTube; xuất thêm bản Shorts 9:16 cùng lúc với bản 16:9.
- **Nhân vật nói khớp miệng**: chọn thư mục nhân vật (thân + các hình miệng, xem `examples/nhan_vat_mau`), nhân vật đứng trong cảnh, miệng cử động theo giọng đọc và tự chớp mắt.
- **Bỏ khoảng lặng** cho video người nói (tab Cắt ghép): giữ nguyên thứ tự, cắt các chỗ im lặng dài hơn mức đặt, chừa một chút trước/sau mỗi câu. Dùng bộ lọc `silencedetect` của FFmpeg (ý tưởng từ auto-editor, không cài thêm gì).
- **Xuất timeline cho Premiere/DaVinci** (tab Cắt ghép): ghi thêm `<tên video>_timeline.xml` (Final Cut Pro 7 XML) gồm các đoạn đã cắt, trỏ về file gốc, để dựng tiếp trong Premiere Pro (File > Import) hoặc DaVinci Resolve (File > Import > Timeline). Hợp nhất với chế độ bỏ khoảng lặng. Timeline không gồm chữ, giọng đọc và nhạc nền; phụ đề dùng file `.srt` xuất kèm. Giữ file gốc ở nguyên chỗ cũ để phần mềm dựng tìm thấy.
- **Tự chép lời bằng Whisper** (tab Chữ & Phụ đề): phụ đề khớp từng từ cho giọng tự thu, hoặc cho tiếng nói trong footage (nghe bản đã cắt). Chạy trên máy bằng faster-whisper (MIT), không cần API key; lần đầu tải mô hình về `~/.video_studio/whisper`. Với giọng tự thu, nếu đã nhập lời thoại ở tab Voice thì phụ đề giữ đúng chữ của lời thoại đó (đúng chính tả, dấu câu), Whisper chỉ dùng để lấy thời gian từng từ; từ Whisper nghe sai được chia đều thời gian giữa hai từ khớp bên cạnh. Lời thoại gần như không khớp file thu (dưới 30% số từ) thì dùng nguyên lời Whisper nghe được. Lời nhận được có thể sai, nên xem lại file `.srt` trước khi đăng.
- **Sửa phụ đề rồi dựng lại**: sửa file `.srt` app đã xuất (Notepad cũng được), chọn nó ở "Dùng file .srt đã sửa" (tab Chữ & Phụ đề) rồi dựng lại. Mốc thời gian chỉ khớp khi giữ nguyên cài đặt dựng: cùng kịch bản và giọng, hoặc chế độ bỏ khoảng lặng; chế độ cắt ngẫu nhiên mỗi lần cắt một khác. File này không được lưu vào preset.
- **Chương YouTube**: trong kịch bản hoạt hình, dòng `# Tên chương` ở đầu cảnh mở một chương. App ghi `<tên video>_chuong.txt` (vd. `00:00 Mở đầu`, `01:25 Gặp bạn mới`) để dán vào mô tả video. Theo hướng dẫn của YouTube (nên kiểm tra lại vì có thể thay đổi), cần ít nhất 3 chương, chương đầu ở 00:00 và mỗi chương dài từ 10 giây.
- Preset lưu thành JSON trong `~/.video_studio/presets`.
- Xuất hàng loạt N phiên bản (mỗi bản một cách cắt khác), có nút dừng và preview nhanh độ phân giải thấp.
- **Hàng đợi dựng** (tab Hàng đợi): viết xong một kịch bản thì bấm "+ Thêm video hoạt hình" (hoặc "+ Thêm video cắt ghép" cho danh sách footage đang chọn), đổi sang kịch bản khác rồi thêm tiếp, cuối cùng bấm "Chạy hàng đợi" để app dựng lần lượt, ví dụ để qua đêm. Mỗi việc giữ nguyên cài đặt lúc thêm (kịch bản, giọng, nhân vật, kênh, thư mục và tên file); tên file được chọn lúc bắt đầu dựng nên không ghi đè video đã có. Lỗi kịch bản biết trước được (cảnh chưa có ảnh, sai tên nền, câu chào mà chưa có linh vật, thiếu file logo...) được báo ngay lúc bấm thêm, kèm cách sửa, để không phải sáng hôm sau mới thấy. Một việc lỗi lúc dựng (mất mạng khi gọi Edge TTS...) được ghi lỗi cạnh việc đó và hàng đợi chạy tiếp việc sau; sửa xong bấm "Dựng lại". Đổi thứ tự bằng Lên/Xuống, thêm việc mới ngay trong lúc đang chạy cũng được. "Mở cài đặt" (hoặc bấm đúp) đưa cài đặt của một việc lên các tab để xem lại. Hàng đợi tự lưu vào `~/.video_studio/queue.json`: tắt app hay mất điện giữa chừng thì mở lại vẫn còn, việc đang dựng dở trở về hàng chờ và dựng lại từ đầu (cảnh đã dựng được lấy lại từ bộ đệm cảnh). Bấm Dừng cũng vậy.

## Cài đặt

1. Cài Python 3.10+ và FFmpeg. Trên Windows: `winget install Gyan.FFmpeg`, rồi mở lại cửa sổ lệnh.
   App tìm FFmpeg theo thứ tự: biến môi trường `VSTUDIO_FFMPEG_DIR`, thư mục `ffmpeg\bin` cạnh app, lối tắt của winget (`%LOCALAPPDATA%\Microsoft\WinGet\Links`), rồi PATH.
2. Windows: chạy `run_windows.bat` (tự tạo môi trường ảo, cài thư viện lần đầu và khi `requirements.txt` thay đổi).
3. Hoặc chạy tay:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
.venv/bin/python -m video_studio
```

## Kịch bản hoạt hình

Các cảnh cách nhau bởi một dòng trống. Dòng đầu của cảnh có thể là `[tên_ảnh.png]` (tính theo thư mục ảnh). Cảnh không ghi ảnh dùng ảnh tiếp theo trong thư mục (sắp theo tên), hết ảnh thì dùng lại ảnh của cảnh trước.

```text
[01_meo_ngu.png]
Ngày xửa ngày xưa, có một chú mèo lười.

Một hôm, chú quyết định đi câu cá.
```

### Ngừng giữa các câu

Dòng `[ngừng: 1s]` (hoặc `[ngừng: 1,5 giây]`, `[nghỉ 2]`, `[pause: 1s]`) giữa hai câu thêm một khoảng lặng sau câu phía trên, ví dụ để chờ phản ứng hay tạo hồi hộp. Tối đa 10 giây mỗi dòng. Dòng ngừng đứng đầu cảnh thì bị bỏ qua, vì cuối cảnh trước đã có khoảng nghỉ (chỉnh ở tab Hoạt hình). Câu không có tên người nói đứng sau dòng ngừng là câu mới của người vừa nói.

```text
[nền: bên ao]
Kể: Chú ếch lặn xuống giếng sâu.
[ngừng: 1.5s]
Kể: Một lúc lâu sau, chú ngoi lên với quả bóng vàng!
```

### Hội thoại

Chọn "Nhân vật nói" là một thư mục chứa nhiều thư mục con, mỗi thư mục con là một nhân vật (tên thư mục = tên trong kịch bản, xem `examples/dan_nhan_vat`). Giọng của từng nhân vật đặt trong `nhanvat.json`:

```json
{ "voice": "vi-VN-NamMinhNeural", "rate": "+5%", "pitch": "-10Hz", "volume": 1.0, "faces": "right" }
```

`faces` là hướng nhân vật đang nhìn trong hình vẽ; app tự lật hình để nhân vật quay vào giữa khung. Edge TTS chỉ có hai giọng tiếng Việt (Hoài My, Nam Minh), cộng thêm các giọng offline (`vi-VN-QuangHuyOffline`, `vi-VN-NgocLanOffline`, `vi-VN-YenNhiOffline`...), nên dùng `pitch` và `rate` để các nhân vật nghe khác nhau.

```text
[bo_song.png]
Ngày xửa ngày xưa, bên bờ sông có hai người bạn.
Mèo: Hôm nay mình đi câu cá nhé!
Chó: Được thôi,
nhưng nhớ mang theo bánh mì.

Kể: Thế là hai bạn lên đường.
```

Thêm biểu cảm trong ngoặc sau tên để đổi mặt, tư thế tay và động tác của nhân vật từ câu đó:

```text
Mầm (vui): Chào các bạn, mình là Mầm!
Mèo (ngạc nhiên): Hả?!
Mèo (giận): Cậu ăn mất cá của tớ đúng không?
Mầm (buồn): Tớ xin lỗi mà...
```

Biểu cảm nhận: `vui` (cũng gõ `cười`, `hào hứng`), `buồn` (`khóc`, `thất vọng`), `giận` (`tức`, `bực`, `cáu`), `ngạc nhiên` (`bất ngờ`, `sợ`, `hoảng`); gõ không dấu cũng được. Biểu cảm giữ đến câu sau của chính nhân vật đó (kể cả lúc đang nghe người khác nói); câu sau không ghi gì thì trở lại mặt bình thường. Biểu cảm không có trong danh sách được báo trước khi dựng và giữ mặt bình thường.

Khi bật "Tự đoán biểu cảm từ câu thoại", câu không ghi biểu cảm được đoán theo dấu hiệu rõ ràng: câu kết thúc bằng `?!`, thán từ đầu câu (`Hả`, `Ơ`, `Ủa`, `Ối`, `Á` → ngạc nhiên; `Hừ`, `Hứ`, `Xì` → giận), tiếng cười, tiếng khóc và vài cụm từ quen thuộc. Câu không có dấu hiệu nào giữ mặt bình thường; ghi `(bình thường)` để không cho app đoán ở một câu.

**Linh vật chào**: điền "Câu chào mở đầu" và/hoặc "Câu chào kết thúc" ở tab Hoạt hình; "Linh vật chào" là tên nhân vật trong dàn (trống = nhân vật đầu tiên theo tên thư mục). App thêm một cảnh ở đầu (dùng ảnh của cảnh đầu) và một cảnh ở cuối (ảnh của cảnh cuối), linh vật nói với mặt vui và vẫy tay. Nhân vật tự vẽ không có hình biểu cảm thì vẫn dùng hình thường.

Dòng không có tên nối tiếp lời của dòng trước; `Kể:` là lời người dẫn chuyện (giọng ở tab Voice). Tên không phân biệt hoa thường; gõ không dấu (`Meo:` cho `Mèo`) cũng được nếu không trùng nhân vật khác, còn gõ sai dấu thì không được nhận. Trong mỗi cảnh chỉ những nhân vật có lời mới xuất hiện, xếp từ trái sang phải theo thứ tự nói.

**Máy quay** "Cận người nói + ô người nghe": trong cảnh có từ hai nhân vật, mỗi lượt lời là một cú máy cận người đang nói (to, giữa khung), người vừa nói trước đó (hoặc sắp nói) hiện trong ô nhỏ góc trên phải. Lời người dẫn chuyện quay toàn cảnh. Câu ngắn của người được quay cận hiện thành bong bóng lời phía trên đầu và không lặp lại ở phụ đề (file `.srt` vẫn đủ mọi câu).

**Nền vẽ sẵn**: thay dòng `[tên_ảnh]` ở đầu cảnh bằng `[nền: <tên nền>]`, với tên nền là một trong: lâu đài, khu rừng, bên ao (hoặc bên giếng), làng quê, trong cung điện, bờ biển, đêm trăng, lớp học (hoặc trường học), thành phố (hoặc đường phố), công viên, phòng ngủ, phòng khách (hoặc trong nhà). Gõ không dấu cũng được (`[nen: lau dai]`). Nền được vẽ đúng kích thước video và để trống phần dưới cho nhân vật đứng.

**Âm thanh theo cảnh**: cảnh dùng nền vẽ sẵn tự có tiếng nền hợp cảnh; ảnh bạn tự chọn thì không có, trừ khi ghi dòng `[âm thanh: ...]` ở bất kỳ dòng nào trong cảnh (thường ngay dưới dòng nền/ảnh). Dòng này chỉ áp dụng cho cảnh đó:

```text
[nền: lâu đài]
[âm thanh: mưa + gió]
Kể: Đêm ấy trời đổ mưa to.
```

Tiếng có sẵn: rừng, bên ao (cũng gõ `nước`, `ếch`), suối, biển (`sóng`), đêm (`dế`), làng quê, công viên, ngoài lâu đài, trong cung điện, trong nhà (`phòng`, `lớp học`, đồng hồ tích tắc), thành phố (`xe cộ`), mưa, gió. Gộp nhiều tiếng bằng `+`, `,` hoặc `và`; gõ không dấu cũng được. `[âm thanh: không]` tắt tiếng nền ở cảnh đó. `[âm thanh: tieng_chuong.mp3]` dùng file của bạn (để trong thư mục ảnh hoặc ghi đường dẫn đầy đủ), file ngắn được lặp cho đủ cảnh; file này bạn cần có quyền sử dụng. Tên tiếng sai được báo trước khi dựng. Cảnh linh vật chào dùng tiếng của cảnh đầu/cuối truyện.

**Hoá trang theo kịch bản**: thêm dòng `Tên = mô tả` (thường ở đầu kịch bản) để app tự tạo nhân vật, không cần mở cửa sổ Tạo nhân vật:

```
Ếch = slime xanh lá, mắt ếch, vương miện, giọng nam
Công chúa = slime hồng, tóc vàng gợn sóng, váy tím, vương miện, mi cong, mắt to
Phù thuỷ = mũ phù thuỷ, giọng bà già
Bút = slime xanh dương, mũ lưỡi trai, khăn quàng đỏ, giọng trẻ con
Thầy giáo = gấu nâu, kính, cà vạt, giọng nam
```

Mô tả là các cụm cách nhau bởi dấu phẩy. App hiểu: loài (slime, mèo, chó, thỏ, gấu, người, quái vật; không ghi là slime), màu (xanh lá, xanh dương, xanh ngọc, hồng, đỏ, cam, vàng, tím, trắng, xám, nâu, đen, be), `tóc <màu>` (slime sẽ có tóc dài), trang phục (mắt ếch, vương miện, vương miện công chúa, mũ phù thuỷ, áo choàng, râu, tóc dài, tóc gợn sóng, tóc búi, váy xoè, mi cong, nơ, nơ cổ, kính, mũ, khăn, tai nghe, mầm lá, và đồ đời thường: mũ lưỡi trai, khăn quàng đỏ, cà vạt, kính râm hoặc kính đen, mũ tốt nghiệp, mũ đầu bếp, tạp dề), mắt (mắt to, mắt nhỏ, mắt tròn) và giọng (giọng nam, giọng nữ, giọng trầm, giọng cao, giọng trẻ con, giọng ông già, giọng bà già). Màu đi chung cụm với món đồ (`mũ đỏ`) là màu món đồ, không đổi màu nhân vật; `váy tím` đổi màu váy. Cụm không hiểu được (ví dụ `đũa thần lấp lánh`) được báo trước khi dựng và bỏ qua. Nhân vật hoá trang trùng tên với nhân vật trong thư mục dàn nhân vật sẽ thay cho nhân vật đó.

Khi bật giọng AI, mỗi cảnh dài bằng lời đọc cộng thời gian nghỉ; khi tắt voice, mỗi cảnh dài theo "Giây/cảnh". Dùng 16:9 cho video YouTube thường, 9:16 cho Shorts. Ô "Khung hình" có ở cả tab Hoạt hình và tab Cắt ghép (hai ô là một).

## Tạo nhân vật

Tab Hoạt hình → "Tạo nhân vật…": chọn tên (tên này dùng trong kịch bản, ví dụ `Lan: Chào bạn!`), loài, màu da/lông, màu áo/bụng, màu tóc, giọng và cao độ.

- **Người (nét vẽ tay)**: nửa người, phong cách minh hoạ, ráp từ bộ [Notionists](https://heyzoish.gumroad.com/l/notionists) của Zoish (giấy phép CC0, dùng thương mại không cần ghi nguồn; lấy qua [DiceBear](https://www.dicebear.com)). Chọn kiểu tóc, áo, tay (cầm điện thoại, chỉ tay...), mắt, lông mày, mũi, kính, râu. Nhân vật nhìn nghiêng nên app tự lật để hai người quay vào nhau.
- **Slime, mèo, chó, thỏ, gấu, người hoạt hình, quái vật**: app tự vẽ, toàn thân, chọn kiểu mắt và tối đa ba phụ kiện cùng lúc (nơ, kính, mũ, khăn, vương miện, tai nghe, mầm lá, nơ cổ, và đồ hoá trang: mắt ếch, vương miện công chúa, tóc dài, tóc gợn sóng, tóc búi hai bên, váy xoè, mi cong, mũ phù thuỷ, áo choàng, râu; đồ đời thường: mũ lưỡi trai, khăn quàng đỏ, cà vạt, kính râm, mũ tốt nghiệp, mũ đầu bếp, tạp dề). Ô "Mẫu linh vật" có 11 slime dựng sẵn; chọn một mẫu rồi đổi tên, màu, đồ tuỳ ý. Ô "Xem biểu cảm" cạnh khung xem trước cho xem từng biểu cảm. Khung bên phải xem trước nhân vật đang nói và chớp mắt; nút "Ngẫu nhiên" để thử nhanh.

"Lưu nhân vật" ghi vào `<thư mục dàn nhân vật>/<tên>/` đủ `body.png`, `mouth_X..H.png`, `blink.png`, mắt liếc `look_l.png`/`look_r.png`, lớp biểu cảm (`body_vui.png`, `blink_gian.png`, `mouth_X_buon.png`...) và `nhanvat.json`, rồi tự chọn thư mục đó làm "Nhân vật nói". Tạo vài nhân vật vào cùng một thư mục là có ngay dàn nhân vật cho hội thoại. Các file là PNG thường nên bạn có thể mở bằng phần mềm vẽ để chỉnh thêm.

Muốn nhân vật riêng hơn thì tự vẽ theo hướng dẫn bên dưới. Bộ Notionists vẽ miệng theo biểu cảm nên app chọn 9 kiểu môi gần nhất với 9 khẩu hình; khớp miệng không chính xác bằng hình tự vẽ riêng cho từng khẩu hình. Biểu cảm của kiểu nét vẽ tay chỉ đổi mắt, lông mày và cử chỉ tay có sẵn trong bộ (vẫy tay, chỉ tay), nên nhẹ hơn các loài app tự vẽ, và không có mắt liếc.

Nhân vật tự vẽ muốn có biểu cảm thì thêm `body_<bc>.png` (mặt và tư thế của biểu cảm, thay `body.png`), tuỳ chọn `blink_<bc>.png` và `mouth_X_<bc>.png` (miệng lúc nghỉ), với `<bc>` là `vui`, `buon`, `gian`, `ngac`. Mắt liếc là `look_l.png`/`look_r.png`, phủ lên mắt như `blink.png`. Nhân vật nửa người (hình chạm đáy khung) nhún xuống thay vì nhảy lên để không lộ mép cắt.

## Nhân vật nói khớp miệng

Khẩu hình miệng lấy theo một trong hai cách:

- **Theo độ to giọng đọc** (mặc định khi chưa có Rhubarb): không cần cài thêm, miệng đóng/mở theo âm lượng.
- **[Rhubarb Lip Sync](https://github.com/DanielSWolf/rhubarb-lip-sync)** (MIT): chính xác hơn, phân biệt được khẩu hình A–H. Tải bản cho hệ điều hành của bạn ở trang Releases, giải nén vào thư mục `rhubarb` cạnh app (hoặc đặt biến `VSTUDIO_RHUBARB`). App dùng bộ nhận dạng `phonetic` (không phụ thuộc ngôn ngữ) cho giọng tiếng Việt.

## Bản .exe cho Windows

Mỗi lần CI chạy, job `windows-exe` đóng gói app bằng PyInstaller, tự kiểm tra bản đóng gói (dựng thử một cảnh có giọng Edge TTS) rồi tải lên mục **Artifacts** của lượt chạy (tab Actions trên GitHub, giữ 30 ngày). Tải `VideoStudio-windows`, giải nén, chạy `VideoStudio.exe`. FFmpeg không đóng gói kèm: cài bằng winget hoặc chép vào `ffmpeg\bin` cạnh file .exe (xem `HUONG_DAN.txt`).

Tự đóng gói trên máy: `py -3 -m pip install -r requirements.txt pyinstaller` rồi `powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1`.

## Kiểm thử

```bash
pip install -r requirements-dev.txt
pytest
VSTUDIO_TEST_TTS=1 pytest -k "tts or voice"   # thêm test gọi Edge TTS thật, cần mạng
VSTUDIO_RHUBARB=đường/dẫn/rhubarb pytest -k rhubarb   # test khớp miệng bằng Rhubarb
```

GitHub Actions (`.github/workflows/tests.yml`) chạy toàn bộ test trên Windows và Ubuntu, gồm cả test Edge TTS thật và test kiểm tra tiêu đề tiếng Việt thực sự được vẽ lên khung hình.

## Cấu trúc

| File | Vai trò |
|---|---|
| `video_studio/settings.py` | Cài đặt dạng dataclass, lưu/đọc preset |
| `video_studio/planner.py` | Chọn đoạn cắt từ các clip |
| `video_studio/captions.py` | Tạo file ASS cho tiêu đề và phụ đề |
| `video_studio/voice.py` | Edge TTS + mốc thời gian từng từ |
| `video_studio/pipeline.py` | Gọi FFmpeg: cắt, nối, chèn chữ, trộn âm, xuất hàng loạt |
| `video_studio/scenes.py` | Hoạt hình theo cảnh: đọc kịch bản (cả biểu cảm), ảnh chuyển động, động tác, máy quay cận, ghép cảnh |
| `video_studio/thumbnail.py` | Ảnh bìa YouTube |
| `video_studio/branding.py` | Nhận diện kênh: logo góc, màn mở đầu/kết thúc tự tạo hoặc từ file |
| `video_studio/render_queue.py` | Hàng đợi dựng: lưu danh sách việc, dựng lần lượt, việc lỗi không chặn việc sau |
| `video_studio/selftest.py` | Tự kiểm tra bản đóng gói (`VideoStudio.exe --selftest kq.json`) |
| `video_studio/character_maker.py` | Tạo nhân vật: vẽ thân, 9 khẩu hình, mắt nhắm, mắt liếc, biểu cảm, linh vật slime bằng QPainter |
| `video_studio/notionists.py` | Ráp nhân vật nét vẽ tay từ `assets/notionists.json` (CC0, xuất bằng `tools/export_notionists.mjs`) |
| `video_studio/gui/character_dialog.py` | Cửa sổ "Tạo nhân vật" |
| `video_studio/lipsync.py` | Nhân vật nói khớp miệng: khẩu hình từ Rhubarb hoặc độ to, chớp mắt |
| `video_studio/story_writer.py` | Viết kịch bản từ ý tưởng bằng truyện mẫu và khung truyện chung (không cần mạng) |
| `video_studio/backgrounds.py` | Bộ nền vẽ sẵn (cổ tích và đời thường) cho `[nền: ...]` |
| `video_studio/costume.py` | Hoá trang theo kịch bản: dòng `Tên = mô tả` tự tạo nhân vật |
| `video_studio/acting.py` | Tự diễn theo lời thoại: gật, lắc, nghiêng đầu, suy nghĩ, nhấn nhá và phản ứng của người nghe |
| `video_studio/gui/main_window.py` | Giao diện PySide6 |

## Lưu ý sử dụng

Chỉ dùng video, nhạc và hình ảnh bạn sở hữu hoặc có quyền sử dụng. Edge TTS là dịch vụ không chính thức của Microsoft, có thể thay đổi hoặc ngừng bất cứ lúc nào.
