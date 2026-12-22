"""VAD-assisted pause cleanup and sentence timing. Source takes are never rewritten."""

from __future__ import annotations
import difflib
import hashlib
import json
import re
import subprocess
import unicodedata
import wave
from pathlib import Path

import numpy as np

from pipeline_ml import assemble, config
from .project import read_json, write_json


def ranges(data):
    words = data['words']
    norm = lambda s: re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',s)).lower()
    recognized = ''.join(norm(w[2]) for w in words)
    word_at = [i for i, w in enumerate(words) for _ in norm(w[2])]
    match = difflib.SequenceMatcher(None,norm(data['expected']),recognized,autojunk=False)
    known = {word_at[i] for _,b,n in match.get_matching_blocks() if n>=2 for i in range(b,b+n)}
    spans = [tuple(z) for z in data['vad']]
    for i,(start,end,text,probability) in enumerate(words):
        if i not in known or probability < .46:
            continue
        # Whisper can stretch the start of a word over a long pause. Use the
        # word's end as the anchor when the acoustic detector supplies no onset.
        if end-start > .62:
            start=end-.30
        spans.append((start, end))
    spans = [(max(0,a),min(b,data['duration'])) for a,b in spans if a < b]
    merged=[]
    for start,end in sorted(spans):
        if merged and start-merged[-1][1] <= .14:
            merged[-1]=(merged[-1][0],max(merged[-1][1],end))
        else:
            merged.append((start,end))
    return merged

def plan(lang,data):
    duration=data['duration']
    spans=ranges(data)
    if not spans:
        return []
    speech_end_guard = .28 if lang in ('ja','zh') else .25
    # Sentence-final syllables (esp. Japanese devoiced endings) sit below the
    # VAD/word spans; give the trailing edge a wider guard so they survive.
    final_guard = .45 if lang == 'ja' else (.35 if lang == 'zh' else .30)
    speech_start_guard = .19
    gaps=[(0,spans[0][0])] + [(a[1],b[0]) for a,b in zip(spans,spans[1:])] + [(spans[-1][1],duration)]
    edits=[]
    for left,right in gaps:
        first=left==0
        last=right==duration
        lo=left+(0 if first else (final_guard if last else speech_end_guard))
        hi=right-(0 if last else speech_start_guard)
        if hi-lo < .08:
            continue
        db=np.array(data['rms'])[int(np.ceil(lo*20)):int(np.floor(hi*20))]
        noisy=len(db)>0 and float(np.percentile(db,80))>=-60
        if lang=='zh':
            # Keep sentence tails intact (final_guard/speech_end_guard) while gently
            # tightening overly sluggish interior pauses (>0.80s -> ~0.52s) so calm
            # essays stay paced instead of sleepy.
            if not first and not last and right-left > .80:
                target_zh = .52
                keep = max(.10, target_zh - (speech_end_guard + speech_start_guard))
                if hi-lo-keep >= .12:
                    edits.append((lo, hi, keep, 'trim_pause'))
                    continue
            if noisy:
                edits.append((lo,hi,hi-lo,'mute'))
            continue
        target=.52
        if first or last:
            if right-left > (.42 if first else .65):
                keep = min(hi-lo,.08 if first else .18)
                edits.append((lo,hi,keep,'trim_edge'))
            elif noisy:
                edits.append((lo,hi,hi-lo,'mute'))
        elif right-left > .70:
            keep=max(.10,target-(speech_end_guard+speech_start_guard))
            if hi-lo-keep >= .12:
                edits.append((lo,hi,keep,'trim_pause'))
            elif noisy:
                edits.append((lo,hi,hi-lo,'mute'))
        elif noisy:
            edits.append((lo,hi,hi-lo,'mute'))
    return edits

def norm(text):
    return re.sub(r'[^\w]+','',unicodedata.normalize('NFKC',text).casefold()).replace('_','')

def sentences(text,lang):
    pattern=r'[。！？.!?]+[」』”’）)"\]]*' if lang!='en' else r'[.!?]+["”’\')\]]*(?=\s|$)'
    parts=[]
    start=0
    for match in re.finditer(pattern,text):
        stop=match.end()
        if lang=='en' and match[0]=='.':
            prefix=text[start:stop]
            if re.search(r'\b(?:Mr|Mrs|Ms|Dr|Prof|St|vs|etc|Jr|Sr)\.$|\b(?:[A-Za-z]\.){2,}$',prefix):
                continue
        part=text[start:stop].strip()
        if part and norm(part):
            parts.append(part)
            start=stop
    rest=text[start:].strip()
    if rest:
        if norm(rest) or not parts:
            parts.append(rest)
        else:
            parts[-1]+=rest
    return parts

def lines_for_caption(parts,lang):
    limit=112 if lang=='en' else 54
    output=[]
    for part in parts:
        while len(part)>limit:
            target=len(part)/2 if len(part)<=2*limit else .84*limit
            marks = r'[,;:](?=\s)' if lang=='en' else r'[，、：；]'
            candidates=[m.end() for m in re.finditer(marks,part) if 0.42*limit<=m.end()<=limit]
            if not candidates and lang=='en':
                candidates=[m.start() for m in re.finditer(r'\s+',part) if .42*limit<=m.start()<=limit]
            if not candidates:
                break
            cut=min(candidates,key=lambda x:abs(x-target))
            output.append(part[:cut].strip())
            part=part[cut:].strip()
        output.append(part)
    return output

def recognize(text,row):
    x=[]
    chars=[]
    for start,end,word,prob in row['words']:
        w=norm(word)
        if not w:
            continue
        start=max(start,end-.40) if end-start>.72 else start
        for i,char in enumerate(w):
            chars.append(char)
            x.append((start+(end-start)*i/len(w),
                      start+(end-start)*(i+1)/len(w),prob))
    expected=norm(text)
    recognized=''.join(chars)
    alignment=difflib.SequenceMatcher(None,expected,recognized,autojunk=False)
    anchors={}
    for a,b,n in alignment.get_matching_blocks():
        for j in range(n):
            if x[b+j][2]>=.35:
                anchors[a+j]=x[b+j][:2]
    return expected,anchors,alignment.ratio()

def mapped(time,row):
    shift=0
    for cut in row['edits']:
        a,b,n=[cut[k] for k in ('start','end','keep')]
        if time < a:
            break
        if time <= b:
            return a-shift+(time-a)/(b-a)*n
        shift+=b-a-n
    return time-shift

def time_segment(text,row,lang):
    text_parts=lines_for_caption(sentences(text,lang),lang)
    expected,aligned,quality=recognize(text,row)
    if not expected:
        return [{'start':0,'end':round(row['after'],3),'text':text}]
    vad=row['vad']
    duration=row['before']
    first=vad[0][0] if vad else 0
    last=vad[-1][1] if vad else duration
    if aligned:
        head=aligned[min(aligned)][0]
        tail=aligned[max(aligned)][1]
        first=min(first,head) if abs(first-head)<.5 else first
        last=max(last,tail) if abs(last-tail)<.5 else last
    positions=sorted({0,len(expected),*aligned.keys(),*(i+1 for i in aligned)})
    starts={i:a for i,(a,b) in aligned.items()}
    ends={i+1:b for i,(a,b) in aligned.items()}
    times=[]
    for i in positions:
        if i in starts and i in ends:
            times.append((starts[i]+ends[i])/2)
        elif i in starts:
            times.append(starts[i])
        elif i in ends:
            times.append(ends[i])
        else:
            times.append(first if i==0 else last)
    times=np.maximum.accumulate(np.clip(times,0,duration))
    def estimate(i):
        return float(np.interp(i,positions,times))
    result=[]
    cursor=0
    for part in text_parts:
        stop=cursor+len(norm(part))
        left,right=estimate(cursor),estimate(stop)
        if cursor in aligned:
            left=aligned[cursor][0]
        if stop-1 in aligned:
            right=aligned[stop-1][1]
        if cursor==0 and left<first-.42:
            left=first-.12
        if stop==len(expected) and right<last-.30:
            right=last-.05
        result.append({'start':max(0,mapped(left,row)-.055),
                      'end':min(row['after'],mapped(right,row)+.12),'text':part})
        cursor=stop
    assert cursor==len(expected),(row['id'],cursor,len(expected),text_parts)
    after=row['after']
    for i,c in enumerate(result):
        latest=after-.20*(len(result)-i)
        if i:
            prior=result[i-1]
            c['start']=max(c['start'],prior['start']+.20)
            prior['end']=min(prior['end'],c['start']-.015)
        c['start']=min(c['start'],latest)
        c['end']=min(after,max(c['end'],c['start']+.19))
    for c in result:
        c['start']=round(c['start'],3)
        c['end']=round(c['end'],3)
    for i,c in enumerate(result):
        assert 0<=c['start']<c['end']<=after+.00051,(row['id'],c,after)
        if i:
            assert result[i-1]['end']<c['start'],(row['id'],result[i-1],c)
    if quality<.70:
        print('Lower text alignment',lang,row['id'],round(quality,2),flush=True)
    return result


def _decode(source):
    lufs = assemble.loudness(source)
    gain = min(12, max(-18, -18 - lufs)) if lufs is not None else 0
    return np.frombuffer(subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(source), "-ac", "1", "-ar", "24000",
         "-af", f"highpass=f=85,afftdn=nr=12:nf=-55:tn=1,volume={gain:.2f}dB", "-f", "s16le", "-"]), dtype="<i2")


def _write_edited(samples, edits, destination, sr=24000):
    parts, mapped_cuts = [], []
    cursor = 0
    ramp = int(.025 * sr)
    for start, end, keep, kind in edits:
        left, right = round(start * sr), min(len(samples), round(end * sr))
        length = right - left if kind == "mute" else round(keep * sr)
        if left < cursor or right - left < length or length < 2 * ramp:
            continue
        gap = np.zeros(length, dtype="<i2")
        if left:
            gap[:ramp] = samples[left:left+ramp] * np.linspace(1, 0, ramp)
        if right < len(samples):
            gap[-ramp:] = samples[right-ramp:right] * np.linspace(0, 1, ramp)
        parts.extend((samples[cursor:left], gap))
        mapped_cuts.append({"start": left/sr, "end": right/sr, "keep": length/sr, "kind": kind})
        cursor = right
    parts.append(samples[cursor:])
    data = np.concatenate(parts)
    destination.parent.mkdir(parents=True, exist_ok=True)
    pending = destination.with_suffix(".pending.wav")
    with wave.open(str(pending), "wb") as output:
        output.setparams((1, 2, sr, 0, "NONE", "not compressed"))
        output.writeframes(data.tobytes())
    pending.replace(destination)
    return mapped_cuts, len(data)/sr


def _compare_transcript(reference, spoken):
    score = difflib.SequenceMatcher(None, reference, spoken, autojunk=False).ratio()
    tail = difflib.SequenceMatcher(None, reference[-14:], spoken[-14:], autojunk=False).ratio()
    return score, tail


def analyze(root, model_name="large-v3", force=False):
    from faster_whisper import WhisperModel
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    project = config.load(root)
    model = None
    failures = []
    for lang in project.langs:
        settings = project.cfg["languages"][lang]
        texts = project.lang(lang).texts()
        output_cues = {}
        for sid in assemble.order_of(project, lang):
            original = project.lang(lang).segments_dir / f"{sid}.mp3"
            if not original.is_file():
                failures.append(f"{lang}/{sid} 缺配音")
                continue
            clean = project.p(settings["edited_wav"]) / f"{sid}.wav"
            report = root / "work" / "speech" / lang / f"{sid}.json"
            expected = texts[sid]
            with original.open("rb") as media:
                fingerprint = hashlib.file_digest(media, "sha256").hexdigest()
            fingerprint = hashlib.sha256(f"{fingerprint}\n{expected}\n{model_name}\nv5".encode()).hexdigest()
            if not force and report.exists() and clean.exists():
                cached = read_json(report)
                if cached.get("fingerprint") == fingerprint:
                    if cached["passed"]:
                        output_cues[sid] = cached["cues"]
                    else:
                        failures.append(f"{lang}/{sid} 质检未通过，见 {report}")
                    continue
            if model is None:
                use_cuda = False
                try:
                    out = subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                        text=True, timeout=5,
                    )
                    if int(out.strip().splitlines()[0].strip()) >= 4000:
                        use_cuda = True
                except Exception:
                    pass
                if use_cuda:
                    model = WhisperModel(model_name, device="cuda", compute_type="float16",
                                         local_files_only=True)
                else:
                    model = WhisperModel(model_name, device="cpu", compute_type="int8",
                                         cpu_threads=4, local_files_only=True)
            wave_data = _decode(original)
            if not len(wave_data):
                failures.append(f"{lang}/{sid} 音频为空")
                continue
            source = wave_data.astype("float32") / 32768
            # ffmpeg's resampler keeps Whisper/VAD at their native 16 kHz.
            whisper_input = np.frombuffer(subprocess.check_output(
                ["ffmpeg", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
                 "-i", "-", "-ar", "16000", "-f", "f32le", "-"], input=wave_data.tobytes()), dtype="<f4")
            speech = get_speech_timestamps(whisper_input, VadOptions(
                threshold=.55, min_speech_duration_ms=100, min_silence_duration_ms=280, speech_pad_ms=0))
            segments, _ = model.transcribe(whisper_input, language=lang, beam_size=3,
                                           word_timestamps=True,
                                           condition_on_previous_text=False)
            words = [(w.start, w.end, w.word, w.probability) for s in segments for w in s.words]
            transcript = "".join(word[2] for word in words)
            reference, spoken = norm(expected), norm(transcript)
            score, tail_score = _compare_transcript(reference, spoken)
            passed = bool(speech and score >= .80 and tail_score >= .55)
            data = {
                "fingerprint": fingerprint, "id": sid, "duration": len(source)/24000,
                "words": words, "expected": expected, "transcript": transcript,
                "vad": [(s["start"]/16000, s["end"]/16000) for s in speech],
                "rms": [float(10*np.log10(np.mean(source[i:i+1200]**2)+1e-10))
                        for i in range(0, len(source), 1200)],
                "score": score, "tail_score": tail_score, "passed": passed,
            }
            if passed:
                data["edits"], data["after"] = _write_edited(wave_data, plan(lang, data), clean)
                data["before"] = data["duration"]
                if data["before"] - data["after"] > 1:
                    cleaned_segments, _ = model.transcribe(str(clean), language=lang, beam_size=3,
                                                           initial_prompt=expected[:220],
                                                           condition_on_previous_text=False)
                    cleaned_text = norm("".join(s.text for s in cleaned_segments))
                    clean_score, clean_tail = _compare_transcript(reference, cleaned_text)
                    data.update({"clean_score":clean_score, "clean_tail_score":clean_tail})
                    passed = clean_score >= max(.76, score - .08) and clean_tail >= max(.5, tail_score - .2)
                    data["passed"] = passed
                if passed:
                    data["cues"] = time_segment(expected, data, lang)
                    output_cues[sid] = data["cues"]
            if not passed:
                failures.append(f"{lang}/{sid} 质检未通过，见 {report}")
            write_json(report, data)
            print(f"ASR {lang}/{sid} {score:.2f} tail={tail_score:.2f} {'OK' if passed else 'CHECK'}")
        if len(output_cues) == len(assemble.order_of(project, lang)):
            write_json(project.p(settings["sentence_cues"]), output_cues)
    if failures:
        raise ValueError("\n".join(failures))
