"""Genera un Short de ciencia curiosa y lo publica con Schedule & Chill."""
import asyncio, base64, datetime, glob, json, os, random, subprocess, sys, time

VOICE = os.getenv("VOICE") or "es-MX-JorgeNeural"
MODEL = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
PRIVACY = os.getenv("PRIVACY") or "private"
ACCOUNT_ID = int(os.getenv("ACCOUNT_ID") or 1538)
SC = "https://schedulenchill.com/api"
HIST = "history.json"


def http(method, url, **kw):
    import requests
    for i in range(3):
        r = requests.request(method, url, timeout=120, **kw)
        # Solo se reintentan lecturas, para no duplicar publicaciones
        if method == "GET" and r.status_code in (429, 500, 502, 503) and i < 2:
            time.sleep(30)
            continue
        if not r.ok:
            sys.exit(f"Error {r.status_code} en {url}: {r.text[:500]}")
        return r


def gemini(prompt):
    r = http("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
             headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
             json={"contents": [{"parts": [{"text": prompt}]}],
                   "generationConfig": {"responseMimeType": "application/json"}})
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def make_script(used):
    guion = gemini(f"""Escribe un video corto de ciencia curiosa en español neutro.
No repitas estos temas: {used[-200:]}
Solo hechos bien establecidos en libros de texto; nada de mitos ni cifras dudosas.
Entre 60 y 80 palabras en total, en 5 escenas. La primera frase empieza en plena acción, sin saludos ni presentaciones.
Las 5 escenas avanzan del amanecer a la noche.
Responde en JSON: {{"tema": str, "titulo": str (máx 80 caracteres),
"descripcion": str, "hashtags": [3 a 5 strings con #],
"escenas": [{{"texto": str, "escena": "en inglés: qué se ve y qué está pasando ya, con algo cerca, algo en medio y algo al fondo; sin mencionar la hora ni la luz"}}]}}""")
    check = gemini("Revisa estrictamente si este guion tiene datos falsos o exagerados. "
                   'Responde JSON {"correcto": bool, "motivo": str}. Guion: '
                   + json.dumps(guion, ensure_ascii=False))
    if not check["correcto"]:
        print("Guion rechazado:", check["motivo"])
        return None
    return guion


async def speak(text, out):
    import edge_tts
    words = []
    com = edge_tts.Communicate(text, VOICE, rate="+5%", boundary="WordBoundary")
    with open(out, "wb") as f:
        async for c in com.stream():
            if c["type"] == "audio":
                f.write(c["data"])
            elif c["type"] == "WordBoundary":
                start = c["offset"] / 1e7
                words.append((start, start + c["duration"] / 1e7, c["text"]))
    return words


def duration(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                 "format=duration", "-of", "csv=p=0", path]))


LOOK = ("Handmade stop-motion claymation, everything made of soft plasticine with clearly visible "
        "fingerprints, thumb marks and tool grooves, miniature set, macro photograph. "
        "Layered depth: a large object very close to the lens, the main action in the middle, "
        "a detailed background far behind. Action frozen mid-movement, dynamic diagonal pose. "
        "Main subject centered. No text, no letters, no watermark.")
LIGHT = ["pink dawn light, long soft shadows", "bright clear morning light",
         "hard midday sun from above, short shadows", "orange sunset light, very long shadows",
         "deep blue night, a clay lighthouse in the far background casting a warm beam"]


def imagen(scene, light, out):
    url = (f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CF_ACCOUNT_ID']}"
           "/ai/run/@cf/black-forest-labs/flux-1-schnell")
    prompt = f"{scene}. Lighting: {light}. {LOOK}"
    r = http("POST", url, headers={"Authorization": f"Bearer {os.environ['CF_API_TOKEN']}"},
             json={"prompt": prompt[:2048], "steps": 4}).json()
    with open(out, "wb") as fh:
        fh.write(base64.b64decode(r["result"]["image"]))


def motion(i, secs):
    """La camara avanza y se desplaza durante toda la escena, sin pausas."""
    frames = max(2, round(secs * 30))
    p = f"on/{frames - 1}"
    zoom = f"1.08+0.22*{p}" if i % 2 == 0 else f"1.30-0.22*{p}"
    x = f"(iw-iw/zoom)*(0.15+0.7*{p})" if i % 4 < 2 else f"(iw-iw/zoom)*(0.85-0.7*{p})"
    y = f"(ih-ih/zoom)*(0.7-0.4*{p})"
    return ("scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
            f"zoompan=z='{zoom}':x='{x}':y='{y}':d={frames}:s=1080x1920:fps=30,format=yuv420p"), frames


def stamp(t):
    cs = int(round(t * 100))
    return f"{cs//360000}:{cs//6000%60:02d}:{cs//100%60:02d}.{cs%100:02d}"


def subtitles(words, out):
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, Bold, Outline, Alignment, MarginL, MarginR, MarginV
Style: S,DejaVu Sans,82,&H00FFFFFF,&H00000000,-1,6,2,80,80,520

[Events]
Format: Layer, Start, End, Style, Text
"""
    lines = []
    for i in range(0, len(words), 3):
        g = words[i:i+3]
        text = " ".join(w[2] for w in g).replace("{", "").replace("}", "")
        lines.append(f"Dialogue: 0,{stamp(g[0][0])},{stamp(g[-1][1])},S,{text}")
    open(out, "w", encoding="utf-8").write(head + "\n".join(lines) + "\n")


def render(clips, lengths, voice, total):
    ff = ["ffmpeg", "-y", "-loglevel", "error"]
    for i, (clip, secs) in enumerate(zip(clips, lengths)):
        vf, frames = motion(i, secs)
        subprocess.run(ff + ["-i", clip, "-vf", vf, "-frames:v", str(frames), "-an",
                       "-c:v", "libx264", "-preset", "veryfast", f"part{i}.mp4"], check=True)
    open("list.txt", "w").write("".join(f"file 'part{i}.mp4'\n" for i in range(len(clips))))
    cmd = ff + ["-f", "concat", "-safe", "0", "-i", "list.txt", "-i", voice]
    music = glob.glob("music/*.mp3")
    if music:
        cmd += ["-stream_loop", "-1", "-i", random.choice(music), "-filter_complex",
                "[0:v]ass=subs.ass[v];[2:a]volume=0.12[m];[1:a][m]amix=inputs=2:duration=first:normalize=0[a]",
                "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-vf", "ass=subs.ass", "-map", "0:v", "-map", "1:a"]
    subprocess.run(cmd + ["-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "veryfast",
                   "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "video.mp4"], check=True)


def publish(guion):
    auth = {"Authorization": f"Bearer {os.environ['SCHEDULE_TOKEN']}", "Accept": "application/json"}
    size = os.path.getsize("video.mp4")
    s = http("POST", f"{SC}/media/uploads", headers=auth, json={
        "filename": "video.mp4", "mime_type": "video/mp4", "size_bytes": size,
        "alt_text": guion["titulo"][:500]}).json()
    s = s.get("data", s)
    with open("video.mp4", "rb") as f:
        offset = 0
        while chunk := f.read(s["chunk_size"]):
            http("PATCH", f"{SC}/media/uploads/{s['upload_id']}?offset={offset}",
                 headers={**auth, "Content-Type": "application/octet-stream"}, data=chunk)
            offset += len(chunk)
    media = http("POST", f"{SC}/media/uploads/{s['upload_id']}/complete", headers=auth).json()
    media = media.get("data", media)
    desc = guion["descripcion"] + "\n\n" + " ".join(guion["hashtags"]) + "\n\nVoz sintética. Imágenes generadas con IA."
    post = http("POST", f"{SC}/posts", headers=auth, json={
        "content": f"{guion['titulo']}\n{desc}", "account_ids": [ACCOUNT_ID],
        "media_ids": [media["id"]], "publish_now": True,
        "platform_options": [{"account_id": ACCOUNT_ID, "options": {
            "title": guion["titulo"][:100], "description": desc[:5000], "privacy": PRIVACY,
            "category": "28", "made_for_kids": "no", "altered_content": "no"}}]}).json()
    post = post.get("data", post)
    print("Publicación creada:", post["id"], "| privacidad:", PRIVACY)
    for _ in range(30):
        time.sleep(20)
        p = http("GET", f"{SC}/posts/{post['id']}", headers=auth).json()
        p = p.get("data", p)
        estados = [a["pivot"]["status"] for a in p.get("socialAccounts", [])]
        print("Estado:", estados)
        if "failed" in estados or "blocked" in estados:
            sys.exit("La publicación falló: revísala en Schedule & Chill")
        if estados and all(e == "published" for e in estados):
            return
    print("Sigue en proceso: revísala en Schedule & Chill")


def main():
    hist = json.load(open(HIST, encoding="utf-8")) if os.path.exists(HIST) else []
    today = datetime.date.today().isoformat()
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and any(h["fecha"] == today for h in hist):
        return print("Hoy ya hay un video")
    used = [h["tema"] for h in hist]
    for _ in range(3):
        guion = make_script(used)
        if not guion:
            continue
        texts = [e["texto"] for e in guion["escenas"]]
        words = asyncio.run(speak(" ".join(texts), "voz.mp3"))
        total = duration("voz.mp3")
        if 20 <= total <= 40:
            break
        print(f"Duración fuera de rango: {total:.1f} s")
    else:
        sys.exit("No se logró un guion válido")
    counts = [len(t.split()) for t in texts]
    lengths = [total * c / sum(counts) for c in counts]
    clips = []
    for i, e in enumerate(guion["escenas"][:5]):
        imagen(e["escena"], LIGHT[i], f"img{i}.jpg")
        clips.append(f"img{i}.jpg")
    subtitles(words, "subs.ass")
    render(clips, lengths, "voz.mp3", total)
    # Se anota antes de subir: ante un fallo, mejor un día sin video que uno duplicado
    hist.append({"fecha": today, "tema": guion["tema"]})
    json.dump(hist, open(HIST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    publish(guion)


if __name__ == "__main__":
    main()
