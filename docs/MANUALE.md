# STEP Simplifier — Manuale di utilizzo

Autore: Roany Romano · versione 1.1.1 · 7 dicembre 2026

## 1. Introduzione e installazione

STEP Simplifier prepara assiemi STEP per simulazioni termiche, CFD, FEM ed EMC: rimuove minuterie, chiude i fori, elimina dettagli geometrici e sostituisce componenti con primitive, lavorando sulla geometria B-Rep reale. Il file originale non viene mai modificato: ogni operazione avviene su una copia in memoria, è annullabile e viene validata prima di essere accettata.

**Formati letti:** STEP AP203 / AP214 / AP242 (.step, .stp), IGES (.igs, .iges), BREP (.brep). **Formati scritti:** STEP AP203 / AP214 / AP242, IGES, BREP, STL, OBJ.

| Sistema | Pacchetto | Primo avvio |
| --- | --- | --- |
| Windows 10/11 x64 | STEPSimplifier-windows-x64.zip | Scompatta e avvia `STEPSimplifier.exe`; se SmartScreen avvisa: Ulteriori informazioni › Esegui comunque |
| macOS Apple Silicon | STEPSimplifier-macos-arm64.dmg | Trascina l'app in Applicazioni; la prima volta clic destro › Apri |
| macOS Intel | STEPSimplifier-macos-x86_64.dmg | Come sopra |
| Linux x86_64 (glibc 2.35+) | STEPSimplifier-linux-x86_64.tar.gz | `tar xzf` e poi `./STEPSimplifier/STEPSimplifier` |

I pacchetti si scaricano dalla pagina [Actions](https://github.com/roany1/step-simplifier/actions) o, dopo la release, da [Releases](https://github.com/roany1/step-simplifier/releases) del repository. Dai sorgenti servono Python 3.11–3.13: `pip install -r requirements.txt` e poi `python -m stepsimplifier`.

Al primo avvio la lingua segue quella del sistema; si cambia in **Modifica › Preferenze** (serve riavviare). Per provare tutte le funzioni senza un tuo modello usa **Aiuto › Crea modello demo**: genera una custodia elettronica con viti, dadi, rondelle, fori di ogni tipo, raccordi, smussi, scritte, ventilazioni, PCB, dissipatore e ventola.

## 2. L'interfaccia

La finestra ha la vista 3D al centro e cinque pannelli agganciabili, che si possono spostare, chiudere e riaprire da **Visualizza**.

| Zona | Contenuto |
| --- | --- |
| Menu | File, Modifica, Visualizza, Strumenti, Preset, Aiuto |
| Toolbar | Apri, Salva, Esporta, Annulla/Ripristina; viste e modalità di visualizzazione, trasparenza, piano di sezione (asse + posizione), vista esplosa; scorciatoie alle schede e a Proteggi, Rimuovi, Misura, Valida, Ripara, Confronta |
| Assieme (a sinistra) | Albero di assiemi e parti; la spunta mostra/nasconde; colori: blu = modificato, viola = sostituito, verde = protetto; colonne Volume (anche dei sottoassiemi), Part Number e Q.tà; casella di ricerca per nome o part number; pulsanti ⊞ / ⊟ per espandere o comprimere tutto; selezionare un assieme seleziona tutti i figli; clic destro per isolare, nascondere, proteggere, rimuovere, rinominare, esportare, selezionare lo stesso Part Number, espandere o comprimere il ramo |
| Proprietà | Con nulla selezionato: dati del file (schema STEP, sistema di origine, unità, totali). Con una parte: volume, superficie, ingombri, facce, spigoli, solidi, posizione, colore, metadati |
| Semplificazione (a destra) | Scelta del preset e le sette schede verticali delle operazioni |
| Console / Cronologia (in basso) | Messaggi, avvisi e rollback; elenco delle operazioni annullabili |
| Barra di stato | Avanzamento delle elaborazioni in background |

**Colori nella vista 3D:** arancione = candidato in anteprima, rosso = facce che verranno rimosse (fori, feature), blu = modificato, viola = sostituito con primitiva, verde = protetto, azzurro = selezionato. I colori di stato si disattivano da **Visualizza › Colori di stato**.

**Mouse:** sinistro trascina = ruota; centrale o Shift+sinistro = sposta; rotella o destro trascina = zoom; clic = seleziona; Ctrl+clic o Shift+clic = aggiunge/toglie dalla selezione.

**Modalità di selezione** (Visualizza › Selezione): Componenti, Corpi, Facce, Fori / aperture, Contorni, Spigoli, Vertici. In modalità **Fori / aperture** un clic sulla parete di un foro lo evidenzia tutto e lo inserisce nell'elenco di Hole Healing (Ctrl+clic per aggiungerne altri). Facce, contorni e spigoli servono per le misure, per rimuovere nervature e per scegliere le aperture da chiudere; i componenti per tutte le altre operazioni. Selezione nell'albero e nella vista restano sincronizzate.

## 3. Flusso di lavoro consigliato (analisi termica)

Ogni scheda segue lo stesso schema: **Analizza / Anteprima** elenca i candidati e li evidenzia in 3D, togli la spunta a ciò che vuoi conservare, poi **Applica ai selezionati** chiede conferma. Nulla viene modificato senza conferma.

1. **File › Apri CAD** e scegli lo STEP. Controlla nelle Proprietà unità e numero di componenti.
2. Nel pannello Semplificazione scegli il preset **Analisi termica**.
3. **Simulation Preparation › Applica protezioni**: dissipatori, ventole, ventilazioni e interfacce termiche diventano protetti (verdi) e nessuna operazione li toccherà. Proteggi a mano altre parti critiche con **Protect Component** (tasto P).
4. **Remove Fasteners › Analizza**: controlla categoria, confidenza ed evidenze; togli la spunta ai falsi positivi; **Applica**. Con «Chiudi i fori associati» attivo i fori delle minuterie vengono chiusi nella stessa operazione.
5. **Hole Healing**: con «Associati alle minuterie rimosse» vedi i fori rimasti; con «Tutti i fori delle parti» puoi chiuderne altri (es. fori di fissaggio vuoti). Le ventilazioni restano aperte.
6. **Geometry Simplification › Analizza**: raccordi, smussi, scritte e piccole facce in rosso; **Applica**. Poi «Applica strumenti superficie» per unire facce complanari e riparare.
7. **Primitive**: «Seleziona componenti elettronici», verifica la selezione, scegli Oriented Bounding Box con «Preserva volume» e «Sostituisci».
8. **Simulation Preparation › Esegui analisi coppie** per trovare interferenze (da correggere), contatti e gap.
9. **Strumenti › Valida geometria** e **Confronto prima / dopo**.
10. **File › Esporta** › STEP AP242 (o il formato del tuo solutore) e **File › Esporta report** in PDF. Salva il progetto (.ssproj) per riprendere il lavoro.

Se un risultato non ti convince usa **Annulla** (Ctrl+Z): torni allo stato precedente, compresa la geometria.

## 4. Le schede di semplificazione

Ogni scheda ha un campo **Ambito**: «Tutte le parti» oppure «Parti selezionate». Le parti protette vengono sempre saltate.

### 4.1 Remove Fasteners

Riconosce viti, bulloni, dadi, rondelle, rivetti, perni, spine, Seeger, grani, distanziali, prigionieri, inserti filettati ed elementi di fissaggio generici (ogni categoria si attiva separatamente).

- **Dal nome:** norme ISO, DIN, UNI, EN, ASME (es. ISO 4762, DIN 934, UNI 5931), designazioni M6x20 o 1/4-20 UNC, parole chiave in italiano, inglese e tedesco, più le **parole chiave aggiuntive** che scrivi tu (es. PEM, standoff).
- **Dalla geometria:** dimensione, quota di volume, simmetria assiale, cilindri coassiali, testa + gambo, facce esagonali esterne (dado, testa esagonale) o interne (cava esagonale), foro centrale, rapporto lunghezza/diametro, facce di filettatura.
- **Confidenza:** combina le due evidenze; sotto la «confidenza minima» il candidato non viene mostrato. La colonna Evidenze spiega perché una parte è stata riconosciuta.
- **Filettature geometriche:** aggiunge all'elenco le facce di filettatura modellate delle altre parti.

### 4.2 Rimozione manuale

Pulsanti per: componente selezionato (anche il tasto Canc), tutti i componenti identici (stessa definizione o stessa impronta geometrica), componenti dello stesso gruppo, per nome (contiene, carattere jolly, espressione regolare, esatto), per volume, dimensione o superficie sotto una soglia, dentro una regione (coordinate min/max, anche dall'ingombro della selezione), componenti nascosti, conserva solo i selezionati. **Protect Component** e **Rimuovi protezione** valgono per l'intero ramo dell'albero.

### 4.3 Hole Healing

| Opzione | Effetto |
| --- | --- |
| Fori delle viti / dei bulloni rimossi | Considera i fori occupati dalle minuterie rimosse in questa sessione, divise per tipo |
| Passanti, ciechi, filettati, svasati, lamati, cilindrici, conici, aperture irregolari | Tipi di foro da chiudere |
| Esclusivamente i fori selezionati | Chiude solo le righe spuntate dell'elenco |
| Entro un determinato diametro | Applica Diametro minimo / massimo |
| Mantieni ventilazioni | Esclude file di almeno 6 fori uguali in pareti sottili (≤ 5 mm) |
| Mantieni passaggi funzionali | Esclude i fori più grandi di «Passaggio funzionale da Ø» |
| Proteggi i fori selezionati | I fori spuntati non verranno mai chiusi in questa sessione |

**Aperture a profilo costante** (connettori e finestrature, versione 1.1). La forma viene riconosciuta dal contorno, anche se il CAD lo ha spezzato in più archi o segmenti:

| Forma | Come viene riconosciuta |
| --- | --- |
| Rettangolare / quadrata | 4 lati perpendicolari, anche con angoli raccordati |
| Ellittica | Ellisse, anche convertita in B-spline dalle booleane |
| Asolata | 2 lati paralleli + 2 semicerchi |
| Single-D | Cerchio con un lato piatto |
| Double-D | Cerchio con due lati piatti paralleli |
| D-SUB | Trapezio, anche con angoli raccordati |
| Antirotazione | Cerchio con chiavetta o tacca |
| Mista arco-segmento | Altre combinazioni di archi e segmenti |
| Irregolare | Qualsiasi altro contorno chiuso |

Le aperture possono essere passanti o cieche (tasche con fondo piano). Due limiti in più valgono solo per queste aperture: **Spessore massimo parete** (predefinito 10 mm) e **Dimensione massima apertura** (predefinita 50 mm). La chiusura aggiunge esattamente area del profilo × spessore: se il volume aggiunto è diverso o l'ingombro della parte cambia, la modifica viene annullata.

**Dalla vista 3D:** con la modalità di selezione *Facce* scegli la faccia di un pannello e premi **Tutte le aperture della faccia selezionata**: vengono elencate tutte le sue aperture che rispettano i filtri (le ventilazioni restano escluse se l'opzione è attiva). Con **Solo le aperture selezionate in 3D** scegli una parete, un contorno (modalità *Contorni*) o uno spigolo di ciascuna apertura da chiudere.

**Metodi:** *Automatico* prova prima la rimozione delle facce con estensione delle superfici adiacenti, poi il riempimento volumetrico; puoi forzare uno dei due. Ogni foro chiuso aggiunge solo il suo volume: spessori e ingombri non cambiano. Se la ricostruzione non riesce il foro resta aperto e la console lo segnala. **Distanza max elemento-foro** (predefinita 1 mm) regola quanto l'asse della minuteria può scostarsi dall'asse del foro.

### 4.4 Geometry Simplification

| Opzione | Cosa rimuove | Soglia |
| --- | --- | --- |
| Raccordi | Facce di raccordo tangenti alle vicine | Raggio max |
| Smussi | Strisce piane inclinate di 15–75° | Larghezza max |
| Scanalature, piccole cavità, piccoli rilievi | Feature delimitate da un loop chiuso su una faccia | Ingombro e altezza max |
| Incisioni, scritte e loghi | Incavi poco profondi; da 3 in su sulla stessa faccia = scritta | Profondità max incisioni |
| Filettature | Facce spline attorno a un asse cilindrico | — |
| Piccole facce | Facce sotto un'area | Area max |
| Dettagli cosmetici | Raccordi + smussi + incisioni + scritte + piccole facce | soglie sopra |
| Nervature selezionate | Le facce che scegli in 3D (selezione: Facce) | — |

In basso, **Applica strumenti superficie**: piccoli spigoli, unificazione di facce complanari e di superfici cilindriche, eliminazione dei duplicati, riparazione superfici, chiusura dei piccoli gap. **Variazione volume max** (predefinita 5%) scarta ogni modifica che cambierebbe troppo una parte; «Non modificare le facce a contatto» conserva i percorsi termici tra le parti.

### 4.5 Filtro dimensioni

Regole su volume, superficie, lunghezza caratteristica (diagonale dell'ingombro), diametro, spessore, dimensione massima e percentuale del volume totale, con operatori < ≤ > ≥ =, combinate in **AND** (tutte vere) o **OR** (almeno una). **Trova** elenca le parti, **Seleziona in 3D** le mostra, **Rimuovi** le elimina.

### 4.6 Sostituzione con primitive

Sostituisce le parti selezionate con: parallelepipedo, cilindro, sfera, bounding box, oriented bounding box, solido equivalente per volume o per superficie, box personalizzato L×P×H. Opzioni: preserva volume, superficie, centro geometrico, ingombro; la posizione è sempre conservata. Con una **densità** la massa originale viene salvata e la nuova parte riceve una densità equivalente nei metadati. «Seleziona componenti elettronici» trova PCB, connettori, chip, condensatori, alimentatori e moduli dal nome.

### 4.7 Simulation Preparation

- **Protezioni:** superfici di contatto termico, interfacce tra materiali (pad e TIM), dissipatori, alette, ventilazioni, ventole; si applicano con **Applica protezioni**.
- **Semplificazione dei componenti elettronici:** box equivalenti per tutta l'elettronica trovata, con conferma.
- **Analisi coppie:** interferenze (con volume), contatti (entro la tolleranza) e gap (fino al massimo indicato); clic su una riga seleziona le due parti.
- **Volumi fluidi interni / cavità:** aria chiusa all'interno dell'assieme; esiste solo se l'involucro è stagno.
- **Dominio fluido esterno:** box attorno al modello meno tutti i solidi; i margini sono multipli della dimensione del modello in ogni direzione (−x, +x, −y, +y, −z, +z).
- I domini possono essere aggiunti all'albero (gruppo Fluid_…) o esportati a parte.
- **Chiusura delle aperture indesiderate:** apre Hole Healing sulle parti selezionate con le aperture irregolari attive.
- **Unione / separazione dei solidi** selezionati.

## 5. Preset, controllo qualità, esportazione e progetti

### 5.1 Preset

Un preset imposta le opzioni di tutte le schede ma non esegue nulla: le opzioni restano modificabili e le operazioni partono solo da Analizza / Applica.

| Preset | Impostazione principale |
| --- | --- |
| Modalità manuale | Valori predefiniti, nessuna feature preselezionata |
| Semplificazione leggera | Minuterie con confidenza ≥ 85% senza chiudere i fori; incisioni, scritte, piccole facce |
| Semplificazione media | Minuterie ≥ 70%, fori fino a Ø 12 mm, dettagli cosmetici + rilievi e cavità, facce complanari, duplicati |
| Semplificazione aggressiva | Minuterie ≥ 55%, fori fino a Ø 30 mm anche di ventilazione, raccordi fino a R 5, filettature, scanalature, tutti gli strumenti superficie, variazione volume fino al 10% |
| Analisi termica | Minuterie ≥ 70%, fori fino a Ø 12 mm con ventilazioni aperte, dettagli cosmetici, facce di contatto intatte, elettronica in box a volume preservato, protezione di dissipatori, ventole, ventilazioni e TIM |
| CFD interna | Come termica, più rilievi e cavità, chiusura gap e volumi fluidi interni |
| CFD esterna | Fori fino a Ø 30 mm anche di ventilazione, scanalature, unificazioni, filtro dimensioni, dominio fluido esterno |
| FEM strutturale | Fori fino a Ø 8 mm, raccordi e smussi fino a 1 mm, piccoli spigoli, variazione volume max 2%, analisi contatti |
| Analisi EMC | Minuterie ≥ 80% senza chiudere i fori, raccordi fino a 1 mm, elettronica in box, ventilazioni protette |
| Modalità personalizzata | Le tue impostazioni |

Per salvare le impostazioni correnti come preset tuo usa il pulsante disco accanto al preset, oppure **Preset › Salva come preset personalizzato**: compare nell'elenco con una stella.

### 5.2 Controllo qualità

- **Valida geometria:** per ogni parte controlla validità B-Rep, presenza di solidi, spigoli e gusci aperti, spigoli non-manifold, tolleranze troppo grandi (gap), volume negativo e, se lo chiedi, auto-intersezioni (più lento). Le parti con problemi vengono selezionate.
- **Ripara geometria:** ShapeFix, cucitura delle superfici in solidi, orientamento corretto; sulle parti selezionate o su tutte.
- **Rollback automatico:** dopo ogni operazione le parti modificate vengono verificate; se una non è più un solido valido o perde troppo volume torna com'era e la console lo segnala.

### 5.3 Confronto prima / dopo

**Strumenti › Confronto prima / dopo** mostra componenti, facce, spigoli, volume e superficie iniziali e finali, componenti rimossi, fori chiusi e non chiusi, feature rimosse, primitive, percentuale di semplificazione, tempo di elaborazione, rollback ed errori residui. «Stima dimensione STEP finale» calcola la dimensione del file esportato; «Sovrapponi il modello originale» lo disegna in rosso in wireframe sopra quello attuale.

### 5.4 Esportazione

**File › Esporta** (Ctrl+E): scegli il formato (STEP AP242 / AP214 / AP203, BREP, IGES, STL, OBJ) e il contenuto: assieme completo, componenti selezionati, ogni componente in un file separato, modello originale, solo domini fluidi. STEP e IGES mantengono gerarchia, nomi, colori e posizioni; STL e OBJ sono superfici triangolate. Se il percorso coincide con il file originale l'app chiede una conferma esplicita prima di sovrascriverlo.

**File › Esporta report** salva il confronto e il registro di tutte le operazioni in PDF, CSV, JSON o HTML (in base all'estensione scelta).

### 5.5 Progetti e preferenze

**File › Salva progetto** (Ctrl+S) crea un file `.ssproj` con il modello attuale, quello originale, il registro delle operazioni e le impostazioni dei pannelli. Riaprendolo puoi continuare il lavoro e fare il confronto con l'originale; la cronologia di Annulla riparte invece da zero.

**Modifica › Preferenze:** lingua (italiano / inglese, al riavvio), tema scuro, separazione delle parti multi-corpo all'importazione, rollback automatico, numero di livelli di annullamento (predefinito 50).

## 6. Limitazioni, problemi frequenti e scorciatoie

### 6.1 Limitazioni

- **Fori e feature su superfici complesse:** se le facce vicine non si possono estendere per chiudere il vuoto (fori su raccordi o superfici libere) l'operazione fallisce; la parte resta intatta e il motivo appare in console.
- **Riconoscimento minuterie euristico:** controlla sempre l'elenco prima di applicare.
- **Filettature modellate** spesso non sono rimovibili dal kernel; quelle cosmetiche non hanno geometria.
- **Asole aperte su un bordo** non vengono riconosciute: rimuovile come nervature selezionando le facce.
- **Volumi fluidi interni** solo con involucro stagno; l'area di contatto non viene calcolata.
- **Materiali e massa:** quasi mai presenti nello STEP; per la massa serve una densità.
- **Unità:** tutto viene convertito in millimetri.
- **File con superfici B-spline:** piani, cilindri e coni esportati come B-spline vengono riconosciuti (tolleranza 0,0001 mm), ma la chiusura di ogni foro richiede 1–2 secondi invece di circa 0,05.
- **Assiemi molto grandi** (migliaia di parti) non sono ancora stati misurati: le analisi possono richiedere minuti.

### 6.2 Problemi frequenti

| Sintomo | Causa probabile e rimedio |
| --- | --- |
| Una vite non compare tra i candidati | Confidenza sotto la soglia o parte più grande di «Dimensione max minuteria»: abbassa la confidenza, alza la dimensione o aggiungi una parola chiave |
| Una parte normale è riconosciuta come minuteria | Togli la spunta nell'elenco o proteggila (P) |
| Il foro di una vite rimossa non si chiude | Asse fuori dalla distanza di associazione, diametro oltre il massimo, foro protetto o di ventilazione, oppure ricostruzione impossibile (vedi console) |
| «Nessun volume fluido interno chiuso» | L'involucro ha aperture: chiudi ventilazioni e gap, o usa il dominio esterno |
| Feature trovata ma non rimossa | Supera la «Variazione volume max» (es. cava esagonale) o il kernel non riesce a ricostruire: alza la soglia o lasciala |
| «Analizza» chiesto di nuovo prima di Applica | Il modello è cambiato dopo l'analisi: i riferimenti alle facce non valgono più |
| La vista 3D è vuota o nera | Driver OpenGL mancante o datato (anche in macchina virtuale / desktop remoto); il messaggio è in console. Le operazioni funzionano comunque |
| macOS: «app danneggiata» o «sviluppatore non identificato» | Clic destro › Apri, oppure `xattr -dr com.apple.quarantine "/Applications/STEP Simplifier.app"` |

### 6.3 Scorciatoie da tastiera

| Tasto | Azione |
| --- | --- |
| Ctrl+O / Ctrl+S / Ctrl+E | Apri CAD / Salva progetto / Esporta |
| Ctrl+Z / Ctrl+Y (Cmd su Mac) | Annulla / Ripristina |
| Canc | Rimuovi componente selezionato |
| P | Protect Component |
| F2 | Rinomina |
| Esc | Deseleziona e pulisci anteprime |
| F | Adatta alla finestra |
| 0 / 7 / 1 / 3 | Vista isometrica / superiore / frontale / destra |
| Ctrl+7 / Ctrl+1 / Ctrl+3 | Vista inferiore / posteriore / sinistra |
| W / S / E | Wireframe / Ombreggiato / Ombreggiato con spigoli |
| I / H / Shift+H | Isola / Nascondi / Mostra tutto |
| M | Misura (1 o 2 entità selezionate) |
| F1 | Guida rapida |
