<div align="center">

# NobuTelegramUploader

**Carica file e cartelle intere sui tuoi canali e gruppi Telegram, di qualsiasi dimensione, come video che si guardano subito.**
Un'app desktop per Windows che invia col tuo account Telegram (Telethon), non con un bot.

[English](README.md) · **Italiano**

[**⬇ Scarica per Windows**](../../releases/latest) · [Primo avvio](#primo-avvio)

![Versione](https://img.shields.io/badge/versione-3.0-3b7ddd)
![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![Telethon](https://img.shields.io/badge/Telegram-Telethon-26A5E4?logo=telegram&logoColor=white)
![Interfaccia](https://img.shields.io/badge/interfaccia-CustomTkinter-3b7ddd)
![Piattaforma](https://img.shields.io/badge/piattaforma-Windows-444)
![ffmpeg](https://img.shields.io/badge/video-ffmpeg-007808?logo=ffmpeg&logoColor=white)

<img src="docs/screenshots/upload.jpg" width="860" alt="La coda di caricamento di NobuTelegramUploader">

</div>

---

## Cos'è

Le app di Telegram vanno bene per pochi file, non per un archivio di
centinaia di video. NobuTelegramUploader prende file o **cartelle intere**,
li mette in **coda** e li manda uno dopo l'altro al canale o al gruppo che
scegli, **col tuo account** (quindi il limite è 2 GB a file, 4 GB con
Premium, invece dei 50 MB dei bot).

I file troppo grandi vengono **divisi** da soli e seguiti da un
**manifest** con il checksum SHA-256 e il comando per riunirli. I formati
video che Telegram non riproduce (`.ts`, `.mkv`, `.avi`…) vengono prima
**rimessi in MP4**, in pochi secondi e senza perdere qualità, così arrivano
come veri video in streaming, con durata, anteprima e avanzamento.

## Cosa sa fare

| | |
|---|---|
| 📤 **File e cartelle** | Aggiungi file, una cartella intera (con le sottocartelle) o trascinali sulla finestra. Il percorso relativo può finire nella didascalia. |
| 📺 **Qualsiasi canale o gruppo** | Elenca tutti i canali e i gruppi del tuo account, con un filtro di ricerca. Si ricorda l'ultima destinazione. |
| ✂️ **Divisione automatica** | I file sopra la soglia (1950 MB, o 3950 MB con Premium, regolata da sola) partono in pezzi `.part001`, `.part002`…, letti direttamente dal disco senza copie temporanee. |
| 🔐 **SHA-256 + manifest** | Dopo l'ultimo pezzo arriva un messaggio con dimensione, parti, tag, SHA-256 e il comando `copy /b` per ricostruire il file. `ricomponi.py` riunisce le parti e controlla l'hash. |
| 🎞️ **MP4 che si guarda** | `.ts .m2ts .mts .mpg .mpeg .vob .avi .wmv .flv .mkv .webm .ogv .divx .asf .rmvb` vengono rimessi in MP4 con ffmpeg (`-c copy`, faststart). Se il remux non si può fare, ricodifica in H.264. |
| 🖼️ **Metadati e miniatura** | Legge durata, risoluzione e codec con ffprobe, crea la miniatura e manda il video in streaming. |
| 🗜️ **Compressione H.264 a scelta** | libx264 con CRF, preset, riduzione a 1080p / 720p / 480p e una dimensione minima. |
| 🏷️ **Didascalie e hashtag** | Modello di didascalia con `{name} {size} {rel} {date} {duration} {res} {codec} {tags}`, i tuoi tag più quelli automatici (`#1080p #h264 #mp4 #cartella`). |
| ⏯️ **Coda affidabile** | Avvia / Pausa / Salta / Ferma, avanzamento per riga, velocità e tempo rimasto, barra generale, *Riprova falliti*, *Pulisci completati*. La coda viene salvata e la ritrovi al prossimo avvio. |
| 🌊 **FloodWait e nuovi tentativi** | Aspetta da sola il FloodWait di Telegram, riprova con attese crescenti, limite di velocità di caricamento (MB/s) a scelta. |
| 🧹 **Doppioni e pulizia** | Può saltare i file già mandati allo stesso canale e spostare l'originale nel Cestino (o eliminarlo) dopo un caricamento riuscito. |
| 🔒 **Configurazione cifrata** | La sessione salvata si può proteggere con una password (PBKDF2 + Fernet). |

<p align="center">
<img src="docs/screenshots/settings.jpg" width="49%" alt="Impostazioni">
<img src="docs/screenshots/account.jpg" width="49%" alt="Account">
</p>

## Scaricare e installare

Nella release c'è la versione **portatile**: niente installazione e niente Python.

1. Scarica **`NobuTelegramUploader_v3.0.0_portable_win64.zip`** dalla pagina
   **[Releases](../../releases/latest)**.
2. Estrai lo zip dove vuoi (per esempio in `Documenti`). Tieni
   `NobuTelegramUploader.exe` **insieme** alla cartella `_internal`: da solo
   l'exe non funziona.
3. Apri **`NobuTelegramUploader.exe`**. Non ha la firma digitale, quindi
   Windows può mostrare *«PC protetto da Windows»*: clicca
   **Ulteriori informazioni → Esegui comunque**. La prima volta può metterci
   qualche secondo mentre l'antivirus lo controlla.
4. *(Consigliato)* Installa **ffmpeg** per la conversione in MP4, i metadati
   e le miniature. Il modo più veloce, da un terminale:
   ```powershell
   winget install Gyan.FFmpeg
   ```
   oppure scaricalo da [ffmpeg.org](https://ffmpeg.org/download.html) e
   aggiungi la sua cartella `bin` al `PATH`. In *Impostazioni* l'app ti dice
   se ha trovato `ffmpeg/ffprobe`. Senza ffmpeg i file si caricano lo stesso,
   così come sono.

Per toglierla basta cancellare la cartella (e, se vuoi, i file di dati qui sotto).

## Primo avvio

1. Vai su **[my.telegram.org](https://my.telegram.org)** → *API development
   tools* e crea un'app: ottieni un **API ID** e un **API HASH**.
2. Nell'app apri **Account** e scrivi API ID, API HASH e il tuo numero di
   telefono in formato internazionale (`+39…`).
3. Premi **1) Invia codice**, scrivi il codice che ti manda Telegram (e la
   password della verifica in due passaggi, se ce l'hai) e premi
   **2) Accedi**. Le volte dopo si collega da sola.
4. In **Upload** scegli il canale o il gruppo, aggiungi i file con
   **+ File**, **+ Cartella** o trascinandoli, poi premi **Avvia upload**.
   La coda parte solo quando lo premi.

**Dove tiene i suoi dati** (nella tua cartella utente, `%USERPROFILE%`):

| File | Contenuto |
|---|---|
| `.nobu_tg_uploader.json` | impostazioni, API ID/HASH e la **sessione Telegram** (dà accesso pieno al tuo account: proteggila con *Imposta password* se il PC è condiviso) |
| `.nobu_tg_queue.json` | la coda in sospeso |
| `.nobu_tg_uploaded.json` | le firme dei file caricati, per saltare i doppioni |
| `.nobu_tg_tmp\` | cartella di lavoro predefinita per conversioni e miniature (si cambia in *Impostazioni*) |

## Riunire i file divisi

Scarica tutti i pezzi `.partNNN` nella stessa cartella, poi usa il comando
`copy /b` scritto nel messaggio del manifest, oppure:

```powershell
python ricomponi.py video.mp4.part001 --sha256 <hash del manifest>
```

Trova da solo le altre parti, ricostruisce `video.mp4` e lo controlla.

## Avviarlo dal sorgente

```powershell
pip install -r requirements.txt
python nobu_telegram_uploader.py
```

(oppure doppio clic su `avvia.bat`, che usa `pythonw` così non si apre la console).

Per creare la cartella dell'exe con PyInstaller e, se vuoi, l'installer per
utente con [Inno Setup 6](https://jrsoftware.org/isinfo.php):

```powershell
pip install pyinstaller
python build.py              # dist\NobuTelegramUploader\
python build.py --installer  # + installer_output\NobuTelegramUploader_Setup_v3.0.0.exe
python build.py --check      # controlla solo che il sorgente sia tutto cp1252
```

| File | Cosa fa |
|---|---|
| `nobu_telegram_uploader.py` | tutta l'app: interfaccia, accesso a Telegram, coda, divisione, conversione con ffmpeg, configurazione cifrata |
| `ricomponi.py` | riunisce i pezzi `.partNNN` e controlla lo SHA-256 |
| `nobu_telegram_uploader.spec` | spec di PyInstaller (cartella unica, senza console) |
| `build.py` | controlla la codifica del sorgente, lancia PyInstaller e Inno Setup |
| `installer.iss` | script di Inno Setup: installazione per utente, senza permessi di amministratore |
| `avvia.bat` | avvia il sorgente con `pythonw` |

`build.py` rifiuta la build se il sorgente ha caratteri fuori da cp1252:
scrivi il sorgente in ASCII (`gia'`, `piu'`, niente emoji né frecce).

## Note

- Usala solo con contenuti che hai il diritto di condividere e nel rispetto
  dei termini di Telegram.
- NobuTelegramUploader è uno strumento indipendente, non collegato a
  Telegram né approvato da Telegram.
- Questo sorgente è stato recuperato dalla cronologia di sviluppo dopo che la
  cartella originale era andata persa. Ogni file è completo, e lo script
  principale è stato confrontato con l'exe v3.0.0 della release: il codice
  compilato è identico. Il sorgente ha in più una piccola correzione
  successiva che nell'exe non c'è ancora: nella fase finale della conversione
  in MP4 la riga dice *«Finalizzo MP4»* invece di sembrare ferma sull'ultima
  percentuale.

---

<div align="center">
<sub>© 2026 Nobuscimmia. Tutti i diritti riservati.</sub>
</div>
