import subprocess
from pathlib import Path
import sys
import re
import time
from concurrent.futures import ThreadPoolExecutor
import threading

THU_MUC_VIDEO = Path("video")
THU_MUC_XUAT = Path("hls_output")
FFMPEG_PATH = Path("ffmpeg/bin/ffmpeg.exe")
FFPROBE_PATH = Path("ffmpeg/bin/ffprobe.exe")

THU_MUC_XUAT.mkdir(exist_ok=True)
MAX_THREADS = 5
"""
RESOLUCIONES = {
    "360p": ("640x360", "600k"),
    "480p": ("854x480", "1000k"),
    "720p": ("1280x720", "2500k"),
    "1080p": ("1920x1080", "5000k"),
    "4k": ("3840x2160", "8000k")
}"""
RESOLUCIONES = {
    "360p": ("640x360", "600k"),
    "480p": ("854x480", "1000k")
}

progresos = {}
progresos_lock = threading.Lock()

def lay_do_phan_giai(video_path):
    comando = [str(FFPROBE_PATH), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(video_path)]
    kq = subprocess.run(comando, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if kq.returncode != 0 or not kq.stdout.strip():
        return None
    width, height = map(int, kq.stdout.strip().split(','))
    return width, height

def lay_thoi_luong(video_path):
    comando = [str(FFPROBE_PATH), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)]
    kq = subprocess.run(comando, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return float(kq.stdout.strip())
    except:
        return None

def danh_sach_do_phan_giai_hop_le(max_w, max_h):
    return [(ten, size, bitrate) for ten, (size, bitrate) in RESOLUCIONES.items() if int(size.split("x")[0]) <= max_w and int(size.split("x")[1]) <= max_h]

def chuyen_doi_video(video_path):
    ten = video_path.stem
    thu_muc_video = THU_MUC_XUAT / ten
    thu_muc_video.mkdir(parents=True, exist_ok=True)

    print(f"\n🔹 Bắt đầu chuyển đổi: {video_path.name}")

    res_max = lay_do_phan_giai(video_path)
    if not res_max:
        with progresos_lock:
            progresos[ten] = 1.0
        return

    max_w, max_h = res_max
    danh_res = danh_sach_do_phan_giai_hop_le(max_w, max_h)
    duration = lay_thoi_luong(video_path)

    if not duration:
        with progresos_lock:
            progresos[ten] = 1.0
        return

    tien_do = [0.0] * len(danh_res)
    master = thu_muc_video / "index.m3u8"

    with open(master, "w", encoding="utf-8") as mf:
        mf.write("#EXTM3U\n")
        for i, (label, size, bitrate) in enumerate(danh_res):
            out_dir = thu_muc_video / label
            out_dir.mkdir(exist_ok=True)
            print(f"   ▶ {ten} ({label}) ...")

            cmd = [
                str(FFMPEG_PATH), "-y", "-i", str(video_path),
                "-vf", f"scale={size}",
                "-c:a", "aac", "-ar", "48000",
                "-c:v", "h264", "-profile:v", "main",
                "-crf", "20", "-threads", "0",
                "-sc_threshold", "0", "-g", "48", "-keyint_min", "48",
                "-hls_time", "4", "-hls_playlist_type", "vod",
                "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", "2000k",
                "-hls_segment_filename", str(out_dir / f"{label}_%03d.ts"),
                str(out_dir / "index.m3u8")
            ]

            proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            regex = re.compile(r"time=(\d+):(\d+):(\d+)\.(\d+)")

            while True:
                line = proc.stderr.readline()
                if not line:
                    break
                if "time=" in line:
                    m = regex.search(line)
                    if m:
                        h, m_, s, ms = map(int, m.groups())
                        cur = h*3600 + m_*60 + s + ms/100.0
                        p = min(cur / duration, 1.0)
                        tien_do[i] = p
                        with progresos_lock:
                            progresos[ten] = sum(tien_do) / len(tien_do)

            proc.wait()
            mf.write(f"#EXT-X-STREAM-INF:BANDWIDTH={bitrate[:-1]}000,RESOLUTION={size}\n{label}/index.m3u8\n")

    with progresos_lock:
        progresos[ten] = 1.0
    print(f"✅ Hoàn tất {video_path.name}")

def hien_thi(ds):
    while True:
        time.sleep(0.3)
        with progresos_lock:
            dong = " | ".join([f"{t}:{progresos.get(t,0.0)*100:5.1f}%" for t in ds])
            print(dong, end="\r", flush=True)
            if all(progresos.get(t, 0.0) >= 1.0 for t in ds):
                break
    print("\n🎉 Tất cả video đã xong!\n")

print("🔍 Đang tìm video:", THU_MUC_VIDEO.resolve())
videos = list(THU_MUC_VIDEO.glob("*.mp4"))
if not videos:
    print("⚠️ Không có file .mp4")
    sys.exit()

videos = videos[:MAX_THREADS]
ds = [v.stem for v in videos]

with progresos_lock:
    for t in ds:
        progresos[t] = 0.0

thread_disp = threading.Thread(target=hien_thi, args=(ds,), daemon=True)
thread_disp.start()

with ThreadPoolExecutor(max_workers=MAX_THREADS) as pool:
    fut = [pool.submit(chuyen_doi_video, v) for v in videos]
    for f in fut:
        f.result()

thread_disp.join()