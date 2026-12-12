"""A project shaped like design editor-03 (two video clips, eight script lines): six
ready takes, one stale (#5), one that overflows its slot (#6) and, optionally, a draft.
Times are the design's: the ruler shows 0-90 s and the subtitles sit where the design puts them."""
from src.core import takes, timecode
from src.core import timeline as T

S = timecode.US_PER_S

TEXTS = (
    "សួស្តីអ្នកទាំងអស់គ្នា! ថ្ងៃនេះខ្ញុំនឹងបង្ហាញពីរបៀបបង្កើតគណនី Gmail ថ្មីមួយ ជាជំហានៗ។",
    "ជាដំបូង សូមបើកកម្មវិធី Chrome ហើយវាយ gmail.com នៅលើរបារអាសយដ្ឋាន។",
    "នៅទំព័រចូលគណនី សូមចុចលើពាក្យ «បង្កើតគណនី» ដែលនៅខាងក្រោមប្រអប់។",
    "បន្ទាប់មក ជ្រើសរើស «សម្រាប់ផ្ទាល់ខ្លួន» ដើម្បីបង្កើតគណនីប្រើប្រាស់ខ្លួនឯង។",
    "សូមវាយនាមខ្លួន និងនាមត្រកូលរបស់អ្នកឱ្យបានត្រឹមត្រូវ រួចចុចប៊ូតុង «បន្ទាប់»។",
    "ជ្រើសរើសថ្ងៃខែឆ្នាំកំណើត និងភេទរបស់អ្នក។ ព័ត៌មាននេះជួយការពារគណនី។",
    "ឥឡូវនេះ Gmail នឹងស្នើឈ្មោះអ៊ីមែលមួយចំនួន ឬអ្នកអាចបង្កើតឈ្មោះផ្ទាល់ខ្លួន។",
    "សូមបង្កើតពាក្យសម្ងាត់យ៉ាងតិច ៨ តួ ដែលមានអក្សរ លេខ និងសញ្ញាលាយគ្នា។",
)
# (start s, subtitle length s) from the design's percentages of a 90 s ruler
SUBS = ((1, 7), (9, 10), (20, 12), (33, 12), (46, 11), (58, 12), (72, 12), (86, 4))
# take length in seconds per line; #6 is long enough to overflow even at max tempo
TAKES = (6.4, 9.4, 11.4, 11.4, 9.0, 22.0, 11.0, 3.6)
STALE, OVERFLOWING = 5, 6
VIDEO_S = 261                 # 04:21
CUT_S = 48                    # Clip A 00:00-00:48, Clip B 00:48-04:21


def design_project(draft: int = 0) -> T.Project:
    """`draft`: a 1-based line left without a take."""
    p = T.new_project("Gmail")
    p.settings["timing_policy"] = "fit"
    p.media.append(T.Media(id="m_1", path="/videos/gmail.mp4", duration_us=VIDEO_S * S,
                           video=T.VideoInfo(w=3456, h=2164, fps=[60, 1], codec="h264")))
    p.timeline.video.clips.append(T.VideoClip("c_1", "m_1", 0, CUT_S * S, 0))
    p.timeline.video.clips.append(T.VideoClip("c_2", "m_1", CUT_S * S, VIDEO_S * S, CUT_S * S))
    for i, (text, (st, ln), dur) in enumerate(zip(TEXTS, SUBS, TAKES), 1):
        sid = f"s_{i}"
        seg = T.Segment(id=sid, text=text, anchor=T.Anchor("m_1", st * S))
        p.segments.append(seg)
        take = None
        if i != draft:
            h = takes.spec_hash(takes.segment_spec(p, seg))
            take = ("old" + h)[:24] if i == STALE else h
            p.takes[take] = T.Take(file=f"audio/{take}.wav", duration_us=int(dur * S))
        p.timeline.voice.clips.append(T.VoiceClip(id=f"v_{i}", segment=sid, start_us=st * S, take=take))
        p.timeline.sub.clips.append(T.SubtitleClip(id=f"t_{i}", segment=sid, start_us=st * S,
                                                   end_us=(st + ln) * S))
    return T.check(p)
