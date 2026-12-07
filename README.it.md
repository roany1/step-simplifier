# STEP Simplifier & Defeaturing Tool

**Autore: Roany Romano** · Licenza MIT · [English version](README.md)

Applicazione desktop (Windows 11, macOS Intel, macOS Apple Silicon, Linux) che
importa assiemi STEP / IGES / BREP, li semplifica operando sulla **geometria
B-Rep reale** (kernel Open CASCADE) ed esporta modelli puliti pronti per
simulazioni **termiche, CFD, FEM ed EMC** con altri programmi.

Flusso tipico: rimuovi viti, dadi e rondelle → chiudi i fori che lasciano →
rimuovi raccordi, smussi, incisioni e scritte → sostituisci PCB e componenti con
blocchi equivalenti → estrai il dominio fluido → esporta un nuovo STEP. Il file
originale non viene mai modificato: ogni modifica avviene su una copia in memoria,
è annullabile e viene validata prima di essere accettata.

📘 **[Manuale di utilizzo](docs/MANUALE.md)**

![Screenshot](docs/screenshot_it.png)

## Funzionalità

Legenda: ✅ implementato e coperto da test · ⚠️ implementato con un limite dichiarato più sotto.

| Area | Cosa fa | Stato |
|---|---|---|
| Importazione | STEP AP203 / AP214 / AP242, .stp, BREP, IGES; assiemi, sottoassiemi, istanze, nomi, part number, colori, posizionamenti, metadati dell'header (schema, sistema di origine, unità del file); nomi duplicati resi univoci; parti multi-corpo separate in corpi | ✅ |
| Albero dell'assieme | espandi / comprimi ramo o tutto l'albero, ricerca, selezione ricorsiva, volume dei sottoassiemi, part number e quantità, seleziona stesso part number | ✅ |
| Visualizzatore 3D | rotazione / panoramica / zoom, viste iso / superiore / inferiore / frontale / posteriore / laterali, wireframe / ombreggiato / ombreggiato con spigoli, trasparenza, piano di sezione con tappo, assi, vista esplosa, selezione singola e multipla di componenti, corpi, facce, spigoli, vertici; isola / nascondi / mostra; colori per selezionati, candidati, modificati, protetti | ✅ |
| Misure | distanza, diametro, raggio, angolo, lunghezza, superficie, volume | ✅ |
| Remove Fasteners | 13 categorie indipendenti + filettature geometriche; riconoscimento da nome, codice, norme ISO / DIN / UNI / EN / ASME, designazioni metriche e in pollici, dimensioni, volume, rapporto L/D, superfici cilindriche, simmetria, facce esagonali, fori; parole chiave dell'utente; elenco dei candidati con confidenza, evidenze e posizione prima di qualsiasi rimozione | ✅ |
| Rimozione manuale | selezionato, identici, stesso gruppo, per nome (contiene / jolly / regex), per volume, dimensione, superficie, dentro una regione, nascosti, conserva solo i selezionati; **Protect Component** | ✅ |
| Automatic Hole Healing | fori delle viti / bulloni rimossi, passanti, ciechi, filettati, svasati, lamati, cilindrici, conici; **aperture a profilo costante: rettangolari, quadrate, ellittiche, asolate, Single-D, Double-D, D-SUB, antirotazione, miste arco-segmento, irregolari**; tutte le aperture di una faccia selezionata o solo quelle scelte in 3D; solo i fori spuntati, intervallo di diametro, spessore massimo parete, dimensione massima apertura, mantieni ventilazioni e passaggi funzionali, proteggi fori; spessore della parete conservato | ✅ |
| Geometry Simplification | raccordi, smussi, scanalature, incisioni, scritte e loghi, filettature, piccoli rilievi, piccole cavità, nervature selezionate, piccoli spigoli, piccole facce, dettagli cosmetici, unificazione facce complanari, unificazione superfici cilindriche, duplicati, riparazione superfici, piccoli gap — ognuno con soglie e anteprima 3D | ✅ / ⚠️ |
| Filtri dimensionali | volume, superficie, lunghezza caratteristica, diametro, spessore, % del volume totale, combinati con AND / OR | ✅ |
| Sostituzione con primitive | parallelepipedo, cilindro, sfera, bounding box, oriented bounding box, equivalente per volume, equivalente per superficie, box personalizzato; preserva volume, superficie, centro, posizione, ingombro, massa (con densità inserita) | ✅ |
| Simulation Preparation | protezione dissipatori, alette, ventole, ventilazioni, interfacce termiche, facce di contatto; semplificazione elettronica; interferenze, contatti, gap; volumi fluidi interni / cavità; dominio fluido esterno con margini; chiusura delle aperture indesiderate; unione e separazione dei solidi | ✅ / ⚠️ |
| Preset | Manuale, Leggera, Media, Aggressiva, Termica, CFD interna, CFD esterna, FEM strutturale, EMC, Personalizzato (salvato in JSON) | ✅ |
| Controllo qualità | validità BRepCheck, solidi, spigoli / gusci aperti, spigoli non-manifold, auto-intersezioni (opzionale), gap di tolleranza, volume negativo, variazione di volume / superficie; **Validate** e **Repair**; rollback automatico dei risultati non validi | ✅ |
| Prima / dopo | componenti, parti rimosse, fori chiusi, facce, spigoli, volume, superficie, dimensione file, % di semplificazione, tempo, errori residui; sovrapposizione del modello originale | ✅ |
| Esportazione | STEP AP203 / AP214 / AP242, BREP, IGES (B-Rep esatta, gerarchia, nomi, colori, posizionamenti), STL, OBJ (+MTL); modello completo, parti selezionate, ogni parte separata, modello originale, domini fluidi; report PDF, CSV, JSON, HTML | ✅ |
| Progetti | file `.ssproj` con geometria corrente + originale, cronologia e impostazioni | ✅ |
| Altro | Annulla / Ripristina, elaborazione in background con barra di avanzamento, interfaccia in inglese e italiano, tema chiaro e scuro, funzionamento completamente offline, aggancio per riconoscitori AI/ML | ✅ |

### Come funziona la chiusura dei fori

1. I fori vengono riconosciuti sulla B-Rep della parte: seme = faccia cilindrica
   con normale rivolta verso l'asse; crescita su cilindri / coni coassiali,
   gradini di lamatura, fondi ciechi e facce di filettatura spline.
2. Una minuteria rimossa viene associata ai fori con asse parallelo, entro la
   distanza di associazione e con estensione assiale sovrapposta.
3. Chiusura:
   * **Rimozione facce + estensione / intersezione delle superfici adiacenti** —
     `BRepAlgoAPI_Defeaturing` di OCCT elimina le facce del foro e ricostruisce
     il solido estendendo le superfici vicine (piane, cilindriche o curve)
     (metodi 1, 2 e 3 della specifica);
   * **Riempimento volumetrico** — un tappo con l'inviluppo del foro (o il
     profilo estruso dell'apertura) viene unito con un'operazione booleana e le
     facce complanari vengono unificate (metodo 4);
   * ogni risultato passa da `ShapeFix` (metodo 5) ed è accettato solo se è un
     solido valido, il numero di solidi non cambia e il volume cresce al massimo
     del volume del foro (metodo 6). Altrimenti la geometria originale viene
     conservata e il foro segnalato.

Spessori e dimensioni esterne non cambiano: viene aggiunto solo il volume del foro.

## Installazione ed esecuzione dai sorgenti

Serve Python **3.11, 3.12 o 3.13** (64 bit). Le wheel `cadquery-ocp`
contengono Open CASCADE 8.0 per Windows x64, macOS x86_64, macOS arm64 e Linux.

```bash
git clone https://github.com/<tuo-utente>/step-simplifier.git
cd step-simplifier
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
python -m stepsimplifier                 # oppure: python -m stepsimplifier modello.step
```

*Aiuto › Crea modello demo* scrive uno STEP di prova (minuterie con e senza
nome, tutti i tipi di foro, raccordi, smussi, scritte, ventilazioni, PCB,
dissipatore, ventola) per provare ogni funzione.

Verifiche da riga di comando: `python -m stepsimplifier --version`, `python -m stepsimplifier --selftest`.

## Test

```bash
pip install pytest
QT_QPA_PLATFORM=offscreen pytest -q        # PowerShell: $env:QT_QPA_PLATFORM="offscreen"; pytest -q
```

41 test coprono import / export di tutti i formati e schemi STEP, riconoscimento
minuterie, riconoscimento e chiusura fori (con verifica esatta del volume),
rimozione feature, filtri dimensionali, primitive, interferenze / contatti,
domini fluidi, Annulla / Ripristina / rollback automatico, protezione, progetti,
report, preset, traduzioni e un flusso completo dell'interfaccia in inglese e italiano.

## Generare gli eseguibili

| Destinazione | Come |
|---|---|
| Windows 11 x64 | `packaging\build_windows.bat` → `dist\STEPSimplifier\STEPSimplifier.exe` e uno zip; installer opzionale con Inno Setup (`packaging\installer.iss`) |
| macOS Apple Silicon | `bash packaging/build_macos.sh` su un Mac serie M → `dist/STEPSimplifier-macos-arm64.dmg` |
| macOS Intel | `bash packaging/build_macos.sh` su un Mac Intel → `dist/STEPSimplifier-macos-x86_64.dmg` |
| Linux x86_64 | `pyinstaller packaging/stepsimplifier.spec --noconfirm` → `dist/STEPSimplifier/STEPSimplifier` |
| Tutti e tre in automatico | pubblica un tag `v1.0.0` su GitHub: `.github/workflows/build.yml` esegue i test, compila Windows (`windows-latest`), macOS Intel (`macos-15-intel`) e macOS Apple Silicon (`macos-15`), esegue `--selftest` su ogni pacchetto e allega zip / dmg alla release |

Il pacchetto è grande (circa 1 GB decompresso, soprattutto Open CASCADE e le
librerie VTK a cui è collegato). Le build macOS hanno solo una firma ad-hoc: al
primo avvio clic destro › Apri, oppure `xattr -dr com.apple.quarantine "/Applications/STEP Simplifier.app"`.
Per la distribuzione pubblica serve firma e notarizzazione con un Apple Developer ID.

## Pubblicazione su GitHub

```bash
cd step-simplifier
git remote add origin https://github.com/<tuo-utente>/step-simplifier.git
git push -u origin main
git tag v1.0.0 && git push origin v1.0.0     # avvia le build della release
```

## Limitazioni (dichiarate esplicitamente)

* **Operazioni limitate dal kernel.** La chiusura dei fori e la rimozione delle
  feature usano `BRepAlgoAPI_Defeaturing`, che funziona quando le facce
  adiacenti possono essere estese per chiudere il vuoto. Fori che attraversano
  raccordi o superfici libere, e feature su raccordi, possono fallire: vengono
  segnalati e la parte resta invariata.
* **Il riconoscimento delle minuterie è euristico.** È affidabile con nomi
  normalizzati e geometrie tipiche, ma controlla sempre l'elenco dei candidati
  (nulla viene rimosso senza conferma). Riconoscitori basati su machine learning
  si aggiungono con `fasteners.register_recognizer`.
* **Filettature.** Le filettature elicoidali modellate (facce B-spline) spesso
  non sono rimovibili dal kernel; le filettature cosmetiche non hanno geometria.
* **Scanalature, scritte e loghi** vengono riconosciuti quando sono delimitati
  da un loop chiuso su una faccia; le asole aperte su un bordo non vengono
  rilevate (rimuovile come facce selezionate / nervature).
* **Volumi fluidi interni** esistono solo se l'involucro è stagno: chiudi prima
  ventilazioni e gap. Le facce di contatto sono individuate per distanza; l'*area*
  di contatto non viene calcolata.
* **Interfacce tra materiali / massa.** Gli STEP raramente contengono materiali:
  le interfacce si proteggono tramite le facce di contatto e i nomi delle
  interfacce termiche; per preservare la massa serve una densità inserita dall'utente.
* **Unità.** La geometria viene convertita in millimetri all'importazione; le
  unità del file sono mostrate nelle proprietà.
* **Assiemi grandi.** Il codice evita lavoro quadratico (prefiltri NumPy sui
  bounding box, riconoscimento in cache per definizione di parte, presentazioni
  riusate nel visualizzatore), ma le prestazioni sono state misurate solo su
  modelli di decine di parti; la memoria cresce con il numero di facce B-Rep.
* **Piattaforme.** Il nucleo geometrico e l'interfaccia (compresa la vista 3D
  OpenGL reale) sono stati provati su Linux. I pacchetti Windows e macOS vengono
  compilati e auto-verificati dal workflow GitHub; il visualizzatore usa le classi
  di finestra native di Open CASCADE su ogni piattaforma.

## Crediti

Roany Romano — progettazione e sviluppo.
Basato su Open CASCADE Technology (tramite i binding OCP del progetto CadQuery),
Qt for Python (PySide6) e NumPy.
