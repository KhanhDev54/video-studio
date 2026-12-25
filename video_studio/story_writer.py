"""Viết kịch bản hoạt hình từ một ý tưởng ngắn, chạy trên máy, không cần mạng hay API key.

    "Hoàng tử ếch, 1 phút"           -> truyện mẫu có sẵn, cắt/thêm lời cho vừa 1 phút
    "Mèo và Chó đi câu cá, 2 phút"   -> khung truyện chung: mở đầu, gặp khó, cố gắng, thành công, bài học

Kết quả là kịch bản đúng cú pháp của app (dòng hoá trang `Tên = mô tả`, `# chương`, `[nền: ...]`,
`Tên (biểu cảm): lời`, `Kể: lời`) để người dùng sửa lại trước khi dựng. Lời được ghép từ các câu
mẫu viết sẵn trong file này, có vài cách nói cho mỗi câu; "Viết bản khác" đổi `seed` để chọn
cách nói khác. Đây không phải AI: kịch bản đúng khung nhưng ít bất ngờ, nên đọc và sửa lại.

Độ dài chỉ là ước tính theo số tiếng (âm tiết) và tốc độ đọc trung bình đo trên giọng offline,
nên video thật có thể dài/ngắn hơn vài giây tuỳ giọng và cài đặt tốc độ.
"""

from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass, field

from . import backgrounds

# Tiếng đọc mỗi giây ở tốc độ +0%. Đo trên 20 câu của truyện mẫu Hoàng tử ếch (213 tiếng):
# Ngọc Lan 4.24, Mai 4.51, Quang Huy 4.83 (giọng offline). Chưa đo được Edge TTS, có thể khác.
SYLLABLES_PER_SECOND = 4.4
LINE_GAP = 0.25  # khớp scenes.LINE_GAP
SCENE_PAUSE = 0.4  # khớp SceneSettings.pause mặc định
DEFAULT_SECONDS = 60
MIN_SECONDS, MAX_SECONDS = 20, 600


@dataclass
class Draft:
    script: str
    title: str
    seconds: float  # độ dài ước tính
    target: float
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- tiện ích chữ

def _plain(text: str) -> str:
    s = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def syllables(text: str) -> int:
    return len(re.findall(r"\w+", _nfc(text)))


def estimate_seconds(script: str, pause: float = SCENE_PAUSE) -> float:
    """Ước tính độ dài video (giây) của kịch bản khi bật giọng đọc: lời đọc + nghỉ giữa câu + nghỉ cuối cảnh."""
    from .costume import split_script
    from .scenes import pause_value

    _, body = split_script(script)
    total = 0.0
    for block in re.split(r"\n\s*\n", _nfc(body)):
        spoken = []
        for row in block.splitlines():
            row = row.strip()
            wait = pause_value(row)
            if wait is not None:
                total += wait if spoken else 0  # ngừng ở đầu cảnh bị bỏ qua khi dựng
                continue
            if not row or row.startswith("#") or re.match(r"^\[.*\]$", row):
                continue
            m = re.match(r"^([^:]{1,40}):\s*(.*)$", row)
            spoken.append(m.group(2) if m else row)
        if spoken:
            total += sum(syllables(s) for s in spoken) / SYLLABLES_PER_SECOND
            total += LINE_GAP * (len(spoken) - 1) + pause
    return round(total, 1)


# ---------------------------------------------------------------- truyện mẫu
#
# Mỗi cảnh: (chương hoặc None, khoá nền, các dòng). Mỗi dòng: (người nói, biểu cảm, lời, cốt).
# "lời" là một chuỗi hoặc tuple các cách nói khác nhau. cốt=False là câu thêm, chỉ dùng khi cần dài hơn.
# Truyện cổ tích trong đây đều là truyện dân gian/cổ điển đã thuộc phạm vi công cộng; lời viết mới.

K = "Kể"

_TALES = {
    "hoang_tu_ech": dict(
        title="Hoàng tử ếch",
        match=("hoang tu ech", "chang ech", "ech hoang tu", "frog prince"),
        cast={"Ếch": "slime xanh lá, mắt ếch, vương miện, giọng nam",
              "Công chúa": "slime hồng, tóc vàng gợn sóng, váy tím, vương miện công chúa, mi cong, mắt to",
              "Vua": "slime vàng, vương miện, râu, áo choàng, giọng ông già"},
        scenes=[
            ("Mở đầu", "lau_dai", [
                (K, None, ("Ngày xửa ngày xưa, ở một vương quốc xinh đẹp, có một nàng công chúa rất thích quả bóng vàng.",
                           "Ngày xửa ngày xưa, có một nàng công chúa nhỏ sống trong toà lâu đài trắng."), True),
                (K, None, "Ngày nào nàng cũng mang quả bóng vàng ra vườn chơi.", False),
            ]),
            ("Quả bóng vàng", "ao", [
                (K, None, "Một hôm, quả bóng lăn xuống chiếc giếng sâu bên ao.", True),
                ("Công chúa", "buồn", ("Huhu, quả bóng của ta rơi mất rồi!", "Ôi không, bóng của ta! Huhu..."), True),
                ("Ếch", None, "Công chúa đừng khóc. Tôi lặn xuống lấy giúp nhé?", True),
                ("Công chúa", "ngạc nhiên", ("Hả?! Một chú ếch biết nói!", "Ơ, ếch mà cũng biết nói sao?"), True),
                ("Ếch", None, "Tôi chỉ xin được làm bạn với công chúa thôi.", True),
                ("Công chúa", None, ("Được, ta hứa! Mau lấy bóng giúp ta đi.", "Ừ, ta hứa mà. Lấy giúp ta nhé!"), True),
                (K, None, "Chú ếch lặn xuống, mang quả bóng vàng lên trả cho nàng.", True),
                ("Công chúa", "vui", "Bóng của ta đây rồi! Hihi.", False),
                (K, None, "Nhưng vừa lấy được bóng, công chúa chạy một mạch về lâu đài, quên luôn lời hứa.", True),
            ]),
            ("Lời hứa", "cung_dien", [
                (K, None, "Tối hôm đó, có tiếng gõ cửa cung điện. Cộc, cộc, cộc.", True),
                ("Ếch", None, "Công chúa ơi, nàng đã hứa làm bạn với tôi mà.", True),
                ("Công chúa", "giận", ("Hừ, ta không muốn chơi với ếch đâu!", "Hứ, ếch ướt nhẹp thế kia, ta không chơi!"), True),
                ("Vua", None, "Con gái à, đã hứa thì phải giữ lời.", True),
                ("Vua", None, "Chú ếch đã giúp con lúc con cần mà.", False),
                ("Công chúa", "buồn", "Dạ... con xin lỗi. Mời bạn ếch vào nhà.", True),
                (K, None, "Từ hôm đó, công chúa cùng chú ếch ăn chung bàn, chơi chung vườn, và hai bạn ngày càng thân.", True),
            ]),
            ("Bữa tối", "cung_dien", [
                (K, None, "Đến bữa tối, chú ếch nhảy lên bàn, ngồi cạnh đĩa của công chúa.", True),
                ("Ếch", "vui", "Cho tôi ăn chung một chút nhé?", True),
                ("Công chúa", None, "Hmm... thôi được, bạn ăn đi.", True),
                (K, None, "Ăn xong, chú ếch kể cho công chúa nghe bao nhiêu chuyện vui dưới đáy ao.", True),
                ("Công chúa", "vui", "Hihi, bạn kể chuyện hay quá!", True),
            ], True),
            ("Khu vườn", "lau_dai", [
                (K, None, "Những ngày sau, công chúa và chú ếch cùng chơi trong vườn.", True),
                ("Công chúa", "vui", "Bạn ếch ơi, mình thi ném bóng nhé!", True),
                ("Ếch", None, "Ừ! Lần này tôi sẽ bắt được bóng trước khi nó rơi xuống giếng.", True),
                (K, None, "Công chúa nhận ra chú ếch là người bạn tốt bụng và vui tính.", True),
            ], True),
            ("Phép màu", "dem", [
                (K, None, ("Một đêm trăng, công chúa nắm tay ếch và nói lời cảm ơn thật lòng.",
                           "Một đêm trăng sáng, công chúa mỉm cười cảm ơn người bạn nhỏ."), True),
                ("Công chúa", "vui", "Cảm ơn bạn đã luôn ở bên ta.", False),
                (K, None, "Bỗng một luồng sáng lấp lánh bao quanh chú ếch.", True),
                ("Công chúa", "ngạc nhiên", "Ối! Chuyện gì thế này?!", True),
                ("Ếch", "vui", "Lời nguyền đã được hoá giải! Ta vốn là một hoàng tử.", True),
            ]),
            ("Kết thúc", "lau_dai", [
                (K, None, "Từ đó, hoàng tử và công chúa trở thành đôi bạn tốt nhất vương quốc.", True),
                ("Vua", "vui", "Giữ lời hứa là điều quý giá nhất đấy, các con.", False),
                (K, None, ("Các bạn nhỏ nhớ nhé: đã hứa thì phải giữ lời.",
                           "Câu chuyện nhắc chúng ta: đã hứa điều gì thì phải giữ lời."), True),
            ]),
        ]),
    "tho_va_rua": dict(
        title="Thỏ và rùa",
        match=("tho va rua", "rua va tho", "tho rua"),
        cast={"Thỏ": "thỏ trắng, giọng cao", "Rùa": "slime xanh lá, kính, giọng ông già",
              "Gấu": "gấu nâu, khăn, giọng trầm"},
        scenes=[
            ("Mở đầu", "rung", [
                (K, None, "Ngày xưa, trong khu rừng nọ, có một chú thỏ chạy nhanh nhất rừng.", True),
                ("Thỏ", "vui", ("Ha ha, không ai chạy nhanh bằng tớ đâu!", "Tớ là nhà vô địch chạy nhanh đây!"), True),
                ("Rùa", None, "Chạy nhanh là giỏi, nhưng đừng coi thường người khác nhé.", True),
                ("Thỏ", None, "Bác rùa chậm như thế mà cũng dám nói à?", True),
                ("Rùa", None, "Hay là chúng ta thi chạy một lần xem sao?", True),
                ("Thỏ", "ngạc nhiên", "Hả?! Bác muốn thi với tớ thật sao?", False),
            ]),
            ("Cuộc thi", "lang", [
                ("Gấu", None, "Các bạn sẵn sàng chưa? Một, hai, ba, chạy!", True),
                (K, None, "Thỏ phóng vụt đi như một cơn gió. Rùa thì bò từng bước, từng bước.", True),
                ("Thỏ", "vui", "Hihi, bác rùa còn ở tít đằng sau kìa!", True),
                (K, None, "Thấy mình bỏ xa rùa, thỏ nằm dưới gốc cây nghỉ một chút.", True),
                ("Thỏ", None, "Ngủ một giấc rồi chạy cũng còn kịp chán.", True),
            ]),
            ("Bất ngờ", "rung", [
                (K, None, "Trong lúc thỏ ngủ say, rùa vẫn chăm chỉ bò, không dừng lại phút nào.", True),
                ("Rùa", None, "Chậm một chút cũng không sao, miễn là mình không bỏ cuộc.", False),
                (K, None, "Khi thỏ tỉnh dậy, rùa đã gần tới đích.", True),
                ("Thỏ", "ngạc nhiên", ("Ối! Sao bác rùa ở đằng kia rồi?!", "Hả?! Mình ngủ quên mất rồi!"), True),
                (K, None, "Thỏ chạy hết sức, nhưng đã không kịp nữa.", True),
            ]),
            ("Kết thúc", "lang", [
                ("Gấu", "vui", "Bác rùa về nhất! Hoan hô bác rùa!", True),
                ("Thỏ", "buồn", "Tớ xin lỗi bác rùa. Tớ đã kiêu ngạo quá.", True),
                ("Rùa", "vui", "Không sao đâu. Lần sau mình cùng chạy vui nhé.", False),
                (K, None, ("Câu chuyện nhắc chúng ta: chậm mà chắc, kiên trì sẽ thành công.",
                           "Các bạn nhớ nhé: đừng chủ quan, kiên trì mới là người chiến thắng."), True),
            ]),
        ]),
    "khan_do": dict(
        title="Cô bé quàng khăn đỏ",
        match=("khan do", "quang khan do", "co be quang khan"),
        cast={"Khăn Đỏ": "người, khăn đỏ, mắt to, giọng trẻ con", "Sói": "chó xám, giọng trầm",
              "Bà": "người, tóc búi, kính, giọng bà già"},
        scenes=[
            ("Mở đầu", "lang", [
                (K, None, "Ngày xưa, ở một ngôi làng nhỏ, có cô bé luôn quàng chiếc khăn màu đỏ.", True),
                (K, None, "Ai cũng gọi cô là Khăn Đỏ.", False),
                ("Khăn Đỏ", "vui", "Hôm nay con mang bánh sang thăm bà ạ!", True),
                (K, None, "Mẹ dặn Khăn Đỏ đi thẳng đường lớn, không được la cà nói chuyện với người lạ.", True),
            ]),
            ("Trong rừng", "rung", [
                (K, None, "Đi được một đoạn, Khăn Đỏ gặp một con sói.", True),
                ("Sói", None, ("Chào cô bé. Cháu đi đâu đấy?", "Cô bé xinh xắn ơi, cháu đi đâu một mình thế?"), True),
                ("Khăn Đỏ", None, "Cháu sang nhà bà ở cuối khu rừng ạ.", True),
                ("Sói", None, "Đằng kia có nhiều hoa đẹp lắm, cháu hái một bó tặng bà đi.", True),
                ("Khăn Đỏ", "vui", "Ồ, hoa đẹp quá! Bà sẽ thích lắm.", False),
                (K, None, "Trong lúc Khăn Đỏ mải hái hoa, sói chạy tắt đến nhà bà trước.", True),
            ]),
            ("Nhà bà", "lang", [
                (K, None, "Khi Khăn Đỏ tới nơi, sói đã đội mũ của bà, nằm trên giường.", True),
                ("Khăn Đỏ", "ngạc nhiên", "Bà ơi, sao tai bà to thế?", True),
                ("Sói", None, "Tai bà to để nghe cháu nói rõ hơn.", True),
                ("Khăn Đỏ", "ngạc nhiên", "Thế sao răng bà to thế?!", True),
                ("Sói", "giận", "Răng to để ăn thịt cháu đấy!", True),
            ]),
            ("Kết thúc", "lang", [
                (K, None, "May sao, bác thợ săn đi ngang qua nghe tiếng kêu, chạy vào đuổi sói đi và cứu được bà.", True),
                ("Bà", "vui", "Cháu ngoan của bà, không sao rồi.", True),
                ("Khăn Đỏ", "buồn", "Con xin lỗi, lần sau con sẽ nghe lời mẹ ạ.", True),
                (K, None, "Các bạn nhỏ nhớ nhé: không nói chuyện và đi theo người lạ.", True),
            ]),
        ]),
    "chan_cuu": dict(
        title="Cậu bé chăn cừu",
        match=("chan cuu", "chu be noi doi", "cau be noi doi", "co soi"),
        cast={"Cậu bé": "người, mũ, giọng trẻ con", "Bác nông dân": "người, râu, giọng ông già"},
        scenes=[
            ("Mở đầu", "lang", [
                (K, None, "Ngày xưa, có một cậu bé ngày ngày dắt đàn cừu lên đồi ăn cỏ.", True),
                ("Cậu bé", None, "Chăn cừu chán quá... Mình phải nghĩ trò gì vui mới được.", True),
            ]),
            ("Trò đùa", "lang", [
                ("Cậu bé", "ngạc nhiên", ("Cứu với! Có sói! Có sói!", "Sói đến! Cứu cừu với mọi người ơi!"), True),
                (K, None, "Dân làng vội vàng chạy lên đồi, nhưng chẳng thấy con sói nào.", True),
                ("Cậu bé", "vui", "Ha ha! Cháu đùa thôi mà!", True),
                ("Bác nông dân", "giận", "Không được đùa như thế, cháu hiểu chưa?", True),
            ]),
            ("Lần thứ hai", "lang", [
                (K, None, "Vài hôm sau, cậu bé lại thấy buồn chán.", True),
                ("Cậu bé", "ngạc nhiên", "Sói! Sói đến rồi! Mọi người ơi!", True),
                (K, None, "Dân làng lại bỏ dở công việc, chạy hộc tốc lên đồi.", True),
                ("Cậu bé", "vui", "Hihi, lại bị lừa rồi!", True),
                ("Bác nông dân", "giận", "Lần này là lần cuối đấy nhé!", True),
            ], True),
            ("Sói đến thật", "rung", [
                (K, None, "Một buổi chiều, có một con sói thật từ trong rừng đi ra.", True),
                ("Cậu bé", "ngạc nhiên", "Sói! Sói thật đấy! Cứu với!", True),
                ("Bác nông dân", None, "Chắc thằng bé lại nói dối rồi. Kệ nó.", True),
                (K, None, "Không ai đến giúp, và đàn cừu chạy tán loạn khắp đồi.", True),
            ]),
            ("Kết thúc", "lang", [
                ("Cậu bé", "buồn", "Huhu, cháu xin lỗi. Cháu sẽ không bao giờ nói dối nữa.", True),
                ("Bác nông dân", None, "Biết lỗi là tốt. Cả làng sẽ giúp cháu tìm lại đàn cừu.", False),
                (K, None, "Các bạn nhớ nhé: người hay nói dối thì khi nói thật cũng không ai tin.", True),
            ]),
        ]),
}

# ---------------------------------------------------------------- khung truyện chung

# Từ khoá trong ý tưởng -> nền. Tên nền ghi thẳng trong ý tưởng được backgrounds.scene_key nhận
# trước; bảng này là phương án dự phòng, dòng nào trỏ tới nền chưa có trong bộ nền thì bỏ qua.
_PLACE_HINTS = (
    (("di hoc", "lop", "truong", "co giao", "thay giao", "bai tap", "kiem tra"), "lop_hoc"),
    (("di ngu", "giuong", "ac mong", "giac mo"), "phong_ngu"),
    (("cong vien", "xich du", "tha dieu", "cau truot"), "cong_vien"),
    (("thanh pho", "sieu thi", "xe buyt", "duong pho"), "thanh_pho"),
    (("xem tivi", "phong khach", "o nha", "sinh nhat", "bep", "nau an", "lam banh"), "phong_khach"),
    (("bien", "song", "tam", "cat", "thuyen", "ca map", "ca voi", "ca heo"), "bien"),
    (("cau ca", "boi", "ao", "ho", "gieng", "ech", "vit"), "ao"),
    (("dem", "trang", "sao", "ngu", "ma", "dom dom"), "dem"),
    (("cong chua", "hoang tu", "vua", "hoang hau"), "cung_dien"),
    (("lau dai", "hiep si", "rong"), "lau_dai"),
    (("rung", "cay", "nam", "cam trai", "phieu luu", "kham pha", "soi", "cao"), "rung"),
)
# loài -> mô tả hoá trang mặc định khi ý tưởng chỉ gọi tên loài
_SPECIES = {"meo": ("Mèo", "mèo cam, nơ đỏ"), "cho": ("Chó", "chó nâu, khăn, giọng nam"),
            "tho": ("Thỏ", "thỏ trắng, giọng cao"), "gau": ("Gấu", "gấu nâu, giọng trầm"),
            "slime": ("Slime", "slime xanh dương"), "ech": ("Ếch", "slime xanh lá, mắt ếch, giọng nam"),
            "rua": ("Rùa", "slime xanh lá, kính, giọng ông già"), "soi": ("Sói", "chó xám, giọng trầm"),
            "quai vat": ("Quái vật", "quái vật tím, giọng trầm"), "cong chua": ("Công chúa",
            "slime hồng, tóc vàng gợn sóng, váy tím, vương miện công chúa, mi cong, mắt to"),
            "hoang tu": ("Hoàng tử", "slime xanh dương, vương miện, áo choàng, giọng nam"),
            "phu thuy": ("Phù thuỷ", "slime tím, mũ phù thuỷ, áo choàng, giọng bà già"),
            # Con vật và nhân vật hay gặp trong truyện thiếu nhi mà app chưa có loài riêng: dựng bằng
            # loài gần nhất. Từ một tiếng dễ trùng nghĩa ("voi" = với, "khỉ" = khi, "gà" = ga, "hổ" = hồ,
            # "cáo" = cao, "ong" = ông, "rồng" = rộng) chỉ nhận khi đi sau "con"/"chú" hoặc ghép đôi.
            "ca voi": ("Cá voi", "slime xanh dương, mắt to, giọng trầm"),
            "ca heo": ("Cá heo", "slime xanh ngọc, mắt to, giọng cao"),
            "ca vang": ("Cá vàng", "slime cam, mắt to, giọng trẻ con"),
            "ca map": ("Cá mập", "slime xám, mắt nhỏ, giọng trầm"),
            "con voi": ("Voi", "slime xám, mắt nhỏ, giọng trầm"), "chu voi": ("Voi", "slime xám, mắt nhỏ, giọng trầm"),
            "heo": ("Heo", "slime hồng, mắt tròn"), "con lon": ("Heo", "slime hồng, mắt tròn"),
            "chu lon": ("Heo", "slime hồng, mắt tròn"),
            "con ga": ("Gà", "slime vàng, giọng cao"), "chu ga": ("Gà", "slime vàng, giọng cao"),
            "ga con": ("Gà", "slime vàng, giọng trẻ con"), "vit": ("Vịt", "slime vàng, mắt tròn, giọng cao"),
            "con khi": ("Khỉ", "gấu nâu, mắt to, giọng cao"), "chu khi": ("Khỉ", "gấu nâu, mắt to, giọng cao"),
            "con ho": ("Hổ", "mèo cam, giọng trầm"), "chu ho": ("Hổ", "mèo cam, giọng trầm"),
            "su tu": ("Sư tử", "gấu vàng, giọng trầm"),
            "con cao": ("Cáo", "chó cam, giọng trầm"), "chu cao": ("Cáo", "chó cam, giọng trầm"),
            "chuot": ("Chuột", "slime xám, mắt to, giọng cao"), "nhim": ("Nhím", "slime nâu, mắt nhỏ"),
            "soc": ("Sóc", "thỏ nâu, mắt to, giọng cao"),
            "con ong": ("Ong", "slime vàng, mắt to, giọng cao"), "chu ong": ("Ong", "slime vàng, mắt to, giọng cao"),
            "buom": ("Bướm", "slime tím, mi cong, giọng nữ"), "chim": ("Chim", "slime xanh dương, giọng cao"),
            "con rong": ("Rồng", "quái vật xanh lá, giọng trầm"), "chu rong": ("Rồng", "quái vật xanh lá, giọng trầm"),
            "khung long": ("Khủng long", "quái vật xanh lá, giọng trầm"),
            "robot": ("Robot", "slime xám, kính, giọng nam"), "ro bot": ("Robot", "slime xám, kính, giọng nam"),
            "co giao": ("Cô giáo", "slime hồng, kính, tóc búi, giọng nữ"),
            "thay giao": ("Thầy giáo", "gấu nâu, kính, cà vạt, giọng nam"),
            "hoc sinh": ("Học sinh", "slime xanh dương, mũ lưỡi trai, khăn quàng đỏ, giọng trẻ con"),
            "ba ngoai": ("Bà", "slime tím, tóc búi, kính, giọng bà già"), "ba noi": ("Bà", "slime tím, tóc búi, kính, giọng bà già"),
            "ong ngoai": ("Ông", "slime xám, râu, kính, giọng ông già"), "ong noi": ("Ông", "slime xám, râu, kính, giọng ông già"),
            "dau bep": ("Đầu bếp", "slime trắng, mũ đầu bếp, tạp dề, giọng nam")}
_MASCOTS = {"Mầm": "slime xanh lá, mầm lá, mắt tròn, giọng trẻ con",
            "Bíp": "slime xanh dương, tai nghe, mắt to, giọng nam",
            "Dâu": "slime hồng, nơ, mắt to, giọng trẻ con", "Vương": "slime tím, vương miện, giọng nam",
            "Cam": "slime cam, mũ, mắt nhỏ, giọng nam", "Ngọc": "slime xanh ngọc, kính"}
_FILLER = {"va", "cung", "voi", "chu", "co", "ban", "be", "con", "mot", "hai", "ba", "cac", "nhung", "chuyen",
           "ve", "truyen", "ke", "video", "hoat", "hinh", "phim", "kich", "anh", "chi", "em"}
_CALL = {"ban", "chu", "co", "be", "anh", "chi", "em", "cau"}
_JOIN = {"va", "voi", "cung"}
# Chữ viết hoa đầu ý tưởng nhưng không phải tên người: động từ, từ chỉ nơi chốn, thời gian
_NOT_NAMES = {"di", "hoc", "choi", "lam", "an", "ngu", "tap", "giup", "tim", "xay", "ve", "hat", "nau",
              "o", "tai", "trong", "ngay", "hom", "mua", "khi", "luc", "cuoc", "ngoi", "nha", "chuyen"}
_COLORS = ("xanh dương", "hồng", "cam", "vàng", "tím", "xanh ngọc", "đỏ", "xanh lá")


def rng_color(name: str) -> str:
    """Màu cố định theo tên (cùng tên luôn cùng màu)."""
    return _COLORS[sum(map(ord, name)) % len(_COLORS)]

# Cảnh có cờ thứ tư = True là cảnh phụ, chỉ thêm (theo thứ tự này) khi cần video dài hơn.
_GENERIC = [
    ("Mở đầu", None, [
        (K, None, ("Ngày xửa ngày xưa, ở {noi}, có {ab} là đôi bạn thân.",
                   "Ở {noi} nọ, có {ab} chơi với nhau rất thân."), True),
        ("A", "vui", ("Hôm nay tụi mình {viec} nhé!", "Này {B}, mình cùng {viec} đi!"), True),
        ("B", None, ("Được thôi! Nhưng mình chưa {viec} bao giờ...", "Ừ, hay đấy! Mà {viec} có khó không nhỉ?"), True),
        ("A", None, "Không sao đâu, có tớ ở đây mà.", False),
    ]),
    ("Lần thử đầu tiên", None, [
        (K, None, "Lần đầu tiên, {B} hồi hộp lắm.", True),
        ("B", "ngạc nhiên", ("Ối! Sao lại thế này?!", "Ơ, sao không giống mình nghĩ gì cả?!"), True),
        ("A", None, "Bình tĩnh nào, hít thở thật sâu rồi làm lại nhé.", True),
        ("B", None, "Ừ, mình thử lại.", True),
    ], True),
    ("Gặp khó", None, [
        (K, None, ("Mới bắt đầu, mọi chuyện chẳng dễ chút nào.", "Nhưng {viec} khó hơn hai bạn nghĩ nhiều."), True),
        ("B", "buồn", ("Huhu, khó quá, mình không làm được đâu...", "Ôi, lại hỏng rồi... Mình muốn bỏ cuộc."), True),
        ("A", None, "Đừng bỏ cuộc! Mình thử lại một lần nữa nhé.", True),
        ("B", None, "Hmm... để mình nghĩ xem nên làm thế nào.", False),
    ]),
    ("Suýt bỏ cuộc", None, [
        ("B", "buồn", "Hay là thôi, mình về nhà đi...", True),
        ("A", None, "Không được! Mình đã cố gắng nhiều lắm rồi mà.", True),
        (K, None, "Nghe bạn nói, {B} lấy lại tinh thần.", True),
    ], True),
    ("Nghỉ một chút", None, [
        (K, None, "Tập mãi cũng mệt, hai bạn ngồi nghỉ và chia nhau chiếc bánh.", True),
        ("A", "vui", "Ăn bánh cho có sức nhé!", True),
        ("B", "vui", "Hihi, bánh ngon quá! Ăn xong mình tập tiếp.", True),
    ], True),
    ("Cố gắng", None, [
        (K, None, ("Hai bạn cùng nhau thử lại, từng chút, từng chút một.",
                   "{A} chỉ cho {B} từng bước, cả hai cùng kiên nhẫn tập lại."), True),
        ("A", None, "Cậu làm tốt lắm! Thêm một chút nữa thôi!", True),
        (K, None, "Có lúc mệt, có lúc nản, nhưng không ai buông tay bạn mình.", False),
    ]),
    ("Cơn gió lớn", None, [
        (K, None, "Bỗng trời nổi gió, lá cây bay tứ tung.", True),
        ("B", "ngạc nhiên", "Ối! Gió to quá!", True),
        ("A", None, "Mau nắm tay tớ này!", True),
        (K, None, "Hai bạn nắm chặt tay nhau, chờ cơn gió đi qua rồi lại bắt đầu.", True),
    ], True),
    ("Cách mới", None, [
        ("A", None, "Hmm... hay là mình thử cách khác xem sao?", True),
        ("B", None, "Cách nào cơ?", True),
        ("A", None, "Mình làm chậm lại, từng bước một thôi.", True),
        ("B", "vui", "Đúng rồi! Sao mình không nghĩ ra nhỉ?", True),
    ], True),
    ("Thành công", None, [
        ("B", "ngạc nhiên", ("Ơ! Làm được rồi! Mình làm được rồi!", "Hả?! Thật không thể tin được!"), True),
        ("A", "vui", ("Tuyệt vời! Mình biết cậu làm được mà!", "Hihi, giỏi quá! Hoan hô {B}!"), True),
        ("B", "vui", "Cảm ơn cậu đã luôn ở bên mình.", False),
    ]),
    ("Bài học", None, [
        (K, None, ("Từ hôm đó, {ab} hiểu rằng: có bạn bè bên cạnh thì việc khó mấy cũng làm được.",
                   "Câu chuyện nhắc chúng ta: kiên trì và giúp đỡ nhau thì điều gì cũng làm được."), True),
        ("A", "vui", "Các bạn nhớ nhé, đừng bao giờ bỏ cuộc!", False),
    ]),
]


def _duration(text: str) -> tuple[float | None, str]:
    """Lấy độ dài trong ý tưởng ("1 phút", "90 giây", "1 phút 30") và trả về phần còn lại."""
    t = _nfc(text)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(phút|phut|p\b|m\b|min)\s*(?:(\d+)\s*(?:giây|giay|s\b)?)?", t, re.I)
    if m:
        sec = float(m.group(1).replace(",", ".")) * 60 + (int(m.group(3)) if m.group(3) else 0)
        return sec, (t[:m.start()] + t[m.end():])
    m = re.search(r"(\d+)\s*(giây|giay|s\b|sec)", t, re.I)
    if m:
        return float(m.group(1)), (t[:m.start()] + t[m.end():])
    return None, t


def _find_tale(plain: str) -> str | None:
    for key, tale in _TALES.items():
        if any(p in plain for p in tale["match"]):
            return key
    return None


def _words(text: str) -> list[str]:
    text = re.sub(r"(?i)\b(câu chuyện|kịch bản|truyện|video|phim hoạt hình)\b( về)?", " ", _nfc(text))
    return re.findall(r"[^\W\d_]+", text)


def _characters(idea: str) -> tuple[dict[str, str], str]:
    """Tìm nhân vật trong ý tưởng. Trả về ({tên: mô tả hoá trang}, phần ý tưởng còn lại = việc làm)."""
    words = _words(idea)
    plains = [_plain(w) for w in words]
    cast: dict[str, str] = {}
    used = [False] * len(words)
    i = 0
    while i < len(words):
        w, p = words[i], plains[i]
        two = " ".join(plains[i:i + 2]) if i + 1 < len(words) else ""
        mascot = next((m for m in _MASCOTS if _plain(m) == p), None)
        if mascot and w[0].isupper():
            cast[mascot], used[i] = _MASCOTS[mascot], True
            i += 1
            continue
        sp = two if two in _SPECIES else (p if p in _SPECIES or p == "nguoi" else None)
        if sp:
            n = 2 if sp == two else 1
            name, desc = _SPECIES.get(sp, ("Bạn", "người"))
            nxt = i + n
            # "mèo Miu", "slime Mầm": tên riêng viết hoa ngay sau tên loài
            if nxt < len(words) and words[nxt][0].isupper() and plains[nxt] not in _SPECIES \
                    and plains[nxt] not in _FILLER:
                name = words[nxt]
                desc = _MASCOTS.get(name) or desc
                n += 1
            if name not in cast:
                cast[name] = desc
            for k in range(i, i + n):
                used[k] = True
            i += n
            continue
        # "bạn Cún", "cô Lan": tên riêng viết hoa sau từ gọi người
        if i > 0 and plains[i - 1] in _CALL and w[0].isupper() and p not in _FILLER:
            cast.setdefault(w, f"slime {rng_color(w)}")
            used[i] = used[i - 1] = True
        # "Lan và Minh", "Tí với Tèo", "Lan đi chơi...": tên riêng viết hoa đứng cạnh "và/với/cùng"
        # hoặc ở đầu ý tưởng (trừ khi là động từ viết hoa đầu câu như "Đi câu cá")
        elif (w[0].isupper() and p not in _FILLER and p not in _NOT_NAMES and len(cast) < 3
              and (i == 0 or plains[i - 1] in _JOIN or (i + 1 < len(words) and plains[i + 1] in _JOIN))):
            cast.setdefault(w, f"slime {rng_color(w)}")
            used[i] = True
        i += 1
    rest = [w for w, u, p in zip(words, used, plains) if not u and p not in _FILLER]
    return cast, " ".join(rest).strip()


def _activity(rest: str) -> str:
    act = rest.strip().lower()
    # "học bơi ở bãi biển": nơi chốn đã thành nền, bỏ khỏi việc làm cho câu gọn
    act = re.sub(r"\s+(ở|trên|trong|tại|dưới|bên|ngoài)\s+.*$", "", act).strip()
    if not act:
        return "đi khám phá"
    return act


def _place(idea: str) -> str:
    plain = _plain(idea)
    words = plain.split()
    # Tên nền nằm thẳng trong ý tưởng ("ở lớp học", "trên bãi biển"): ưu tiên cụm dài
    for n in (3, 2):  # một chữ ("biển", "đem") dễ nhầm nghĩa, để bảng gợi ý bên dưới lo
        for i in range(len(words) - n + 1):
            key = backgrounds.scene_key(" ".join(words[i:i + n]))
            if key:
                return key
    for hints, key in _PLACE_HINTS:
        if key in backgrounds.SCENES and any(re.search(rf"\b{h}\b", plain) for h in hints):
            return key
    return "lang"


def _bg(key: str) -> str:
    """Tên nền để ghi vào kịch bản; nền không có trong bộ nền hiện tại thì dùng làng quê."""
    if key not in backgrounds.SCENES:
        key = "lang" if "lang" in backgrounds.SCENES else next(iter(backgrounds.SCENES))
    return backgrounds.SCENES[key].lower()


def _pick(text, rng: random.Random) -> str:
    return rng.choice(text) if isinstance(text, tuple) else text


def _assemble(cast: dict[str, str], scenes, target: float, rng: random.Random,
              subst: dict[str, str]) -> tuple[str, float]:
    """Ghép kịch bản. Câu cốt của cảnh chính luôn có; sau đó bật dần câu thêm (theo thứ tự trong
    truyện), rồi đến cảnh phụ (cảnh có cờ thứ tư = True), cho tới khi gần đủ độ dài mong muốn."""
    scenes = [tuple(sc) + (False,) * (4 - len(sc)) for sc in scenes]
    chosen = [[(who, mood, _pick(text, rng).format(**subst), core) for who, mood, text, core in sc[2]]
              for sc in scenes]
    units: list[tuple] = [("line", si, li) for si, sc in enumerate(scenes) if not sc[3]
                          for li, ln in enumerate(chosen[si]) if not ln[3]]
    units += [("scene", si) for si, sc in enumerate(scenes) if sc[3]]
    on: set[tuple] = set()

    def build() -> str:
        head = [f"{name} = {desc}" for name, desc in cast.items()]
        blocks = []
        for si, (ch, bg_key, _lines, optional) in enumerate(scenes):
            if optional and ("scene", si) not in on:
                continue
            rows = [f"# {ch}"] if ch else []
            rows.append(f"[nền: {_bg(bg_key or subst['_noi_key'])}]")
            for li, (who, mood, text, core) in enumerate(chosen[si]):
                if core or optional or ("line", si, li) in on:
                    name = subst.get(who, who) if who in ("A", "B") else who
                    rows.append(f"{name}{f' ({mood})' if mood else ''}: {text}")
            blocks.append("\n".join(rows))
        return "\n".join(head) + "\n\n" + "\n\n".join(blocks) + "\n"

    script = build()
    for unit in units:
        if estimate_seconds(script) >= target - 3:
            break
        on.add(unit)
        trial = build()
        if estimate_seconds(trial) > target + 8:
            on.discard(unit)
            continue
        script = trial
    return script, estimate_seconds(script)


def _trim(script: str, target: float) -> str:
    """Bản quá dài so với mục tiêu: bỏ bớt cảnh ở giữa (giữ cảnh đầu và cuối)."""
    from .costume import split_script

    costumes, body = split_script(script)
    head = "\n".join(f"{c.name} = {c.description}" for c in costumes)
    blocks = body.split("\n\n")
    while len(blocks) > 2 and estimate_seconds(head + "\n\n" + "\n\n".join(blocks)) > target + 8:
        del blocks[-2]
    return head + "\n\n" + "\n\n".join(blocks) + "\n"


_OFFLINE = {"giọng nam": "giọng nam offline", "giọng ông già": "giọng ông già offline",
            "giọng trẻ con": "giọng trẻ con offline", "giọng cao": "giọng trẻ con offline",
            "giọng trầm": "giọng ông già offline", "giọng bà già": "giọng trầm offline",
            "giọng nữ": "giọng nữ offline"}


def offline_voice(desc: str) -> str:
    """Đổi giọng trong mô tả hoá trang sang giọng offline tương ứng (không ghi giọng = nữ offline)."""
    parts = [p.strip() for p in desc.split(",")]
    voices = [p for p in parts if p.startswith("giọng")]
    rest = [p for p in parts if not p.startswith("giọng")]
    voice = voices[0] if voices else "giọng nữ"
    return ", ".join(rest + [voice if voice.endswith("offline") else _OFFLINE.get(voice, "giọng offline")])


def write_script(idea: str, seconds: float | None = None, seed: int = 0, offline: bool = False) -> Draft:
    """Viết kịch bản từ ý tưởng. `seconds`: độ dài mong muốn; None thì lấy trong ý tưởng
    ("1 phút"), không có thì 60 giây. Cùng ý tưởng và seed thì ra cùng kịch bản.
    `offline`: nhân vật dùng giọng offline (không cần mạng) thay cho giọng Edge TTS."""
    idea = _nfc(idea).strip()
    if not idea:
        raise ValueError("Gõ một ý tưởng, ví dụ “Hoàng tử ếch, 1 phút” hoặc “Mèo và Chó đi câu cá”.")
    found, rest = _duration(idea)
    target = float(seconds if seconds is not None else found or DEFAULT_SECONDS)
    target = max(MIN_SECONDS, min(MAX_SECONDS, target))
    rng = random.Random(f"{_plain(idea)}|{seed}")
    notes: list[str] = []
    plain = _plain(rest)
    tale = _find_tale(plain)
    if tale:
        t = _TALES[tale]
        script, est = _assemble(dict(t["cast"]), t["scenes"], target, rng, {"_noi_key": "lang"})
        title = t["title"]
        if est > target + 8:
            script = _trim(script, target)
            est = estimate_seconds(script)
    else:
        cast, rest_words = _characters(rest)
        names = list(cast)
        pool = [m for m in _MASCOTS if m not in cast]
        rng.shuffle(pool)
        while len(names) < 2:
            extra = pool.pop()
            cast[extra] = _MASCOTS[extra]
            names.append(extra)
        if len(names) > 2:
            notes.append(f"Khung truyện chung chỉ có hai bạn nói ({names[0]}, {names[1]}); "
                         f"{', '.join(names[2:])} đã có dòng hoá trang, bạn tự thêm lời nhé.")
        viec = _activity(rest_words)
        noi_key = _place(rest)
        a, b = names[0], names[1]
        subst = {"A": a, "B": b, "ab": f"{a} và {b}", "viec": viec, "noi": _bg(noi_key), "_noi_key": noi_key}
        script, est = _assemble(cast, _GENERIC, target, rng, subst)
        title = rest.strip(" ,.-") or idea
        title = title[:1].upper() + title[1:]
        notes.append("Ý tưởng không trùng truyện mẫu nào nên app dùng khung truyện chung "
                     "(mở đầu, gặp khó, cố gắng, thành công, bài học). Đọc lại và sửa lời cho hợp ý.")
    if est < target - 10:
        notes.append(f"Bản này dài khoảng {est:.0f} giây, ngắn hơn {target:.0f} giây bạn muốn. "
                     "Thêm lời vào các cảnh hoặc thêm cảnh mới để dài hơn.")
    if offline:
        from .costume import split_script

        cast_rows, body = split_script(script)
        script = "\n".join(f"{c.name} = {offline_voice(c.description)}" for c in cast_rows) + "\n\n" + body + "\n"
    return Draft(script, title, est, target, notes)


def tale_titles() -> list[str]:
    return [t["title"] for t in _TALES.values()]
