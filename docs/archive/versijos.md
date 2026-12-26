# Kas padaryta kiekvienoje versijoje (kūrėjams)

Vartotojams skirtas tekstas - `packaging/README.txt`.

## v0.10.2 — Team išimtas (2026-12-26)
- Savininko sprendimu išimti Team skirtukas, Team fuel, Stint plan ir komandos ryšys (`team.py`, `teamlink.py`,
  `stintplan.py`). Kodas lieka git istorijoje (`ea8b62d`). `config._drop_gone` išvalo likučius iš senų nustatymų.

## v0.10.1 — Studio eksportas ir importas (2026-12-26)
- `studioshare.py`: `.lthstudio` (zip: studio.json, logotipas, medija). Svetimas failas perrenkamas iš žinomų laukų (`clean`),
  failų rūšis - pagal turinį, dydžiai skaičiuojami skaitant. Slapti laukai, eteris, kamera ir surinkta suma neeksportuojami.
- Prieš importą - `studio_undo.lthstudio` programos aplanke („Undo last import“). Langai - `control/studio_share.py`.

## v0.10.0 — komandos kuras, stintų planas, telefonas, kuro atmintis, spalvos (2026-12)
- `team.py / teamlink.py`: kuras ir stintų planas komandai, šifruota (HMAC-SHA256 srautas ir parašas) per MQTT (WSS), raktas - iš komandos kodo.
- `phone.py`: atskiras serveris vietiniam tinklui, įjungiamas ranka, telefonas prijungiamas QR kodu.
- `fuelmem.py` (fuel.json): 20 paskutinių švarių ratų mašinai, trasai ir drėgmei; naudojama tik iki pirmo švaraus rato
  (`PlayerState.fuel_saved / saved_lap`, `TimingEngine.saved_fuel`). Šlapio rato skaičius sausai trasai nenaudojamas.
- `theme.VISION`: reikšminės spalvos daltonikams, patikrintos simuliuojant regėjimą (`tests/test_v010_colours.py`).

## v0.9.3 — audito klaidos, saugumas, apsauga, testai Windows'e (2026-12-26)
- Relative: `engine._excess / lost / hist_l` - sustojus ar šliaužiant sugaištas laikas atimamas iš gap'o; įprastame
  važiavime rezultatas tas pats. Finišas: `_finish_update`, `fin_lap / fin_t`. Laikas: `_race_time`, `_timed_laps_left`.
- Telemetrijos trūkis > 5 s: `_resume` - valoma tik gap'ų istorija. `irsdk.STALE_S`: 15 s be naujo kadro - atsijungiam.
- Padangos: `SessionModel.tire_types`, `tire_wet()`; sūkiai: `shift_rpm / blink_rpm / redline_rpm`.
- `lth_overlays/guard.py`: ribos (LIMITS), užstrigusi UI gija, saugus režimas (run.json), disko valymas, Job Object 3 GB.
  Naujos versijos bandomasis laikotarpis - `updates/trial.json` (lth_boot).
- `config.py`: `config.json.bak`, užrakintas failas neperrašomas. `log.py` (ui.log su riba), `files.py` (atominis rašymas).
- `obs.py`: Sec-Fetch-Site, <= 8 pločiai valdikliui, <= 2 nauji valdikliai per tiką, <= 96 ryšiai, raktas POST'ui.
  `state.json` - tik `alert_set / chat_set`. Studio siunčia pakeitimus (merge patch), taisyklės - `data/stream/logic.js`.
- Po atnaujinimo OBS „LTH Graphics“ puslapis perkraunamas vieną kartą (`ObsWs.old_page`).
- CI: `.github/workflows/ci.yml` - testai Linux ir Windows, supakuotos programos bandymas (`tools/smoke_windows.py`).
  Leidimas publikuoja būtent patikrintą paketą; tos pačios versijos antrą kartą išleisti negalima.
- Priklausomybės su SHA-256 (`packaging/requirements-*.txt`, `tools/update_lock.py`).
- Skaitomumas ant šviesaus vaizdo: temų fonas >= 90 % (`MIN_ALPHA`; Glass ir Minimal 62 % + teksto apvadas `Palette.halo`),
  `_UNDER` tikrina ir šviesų dangų, tamsus tekstas ant ženkliukų - be šešėlio. Config v11: seni 30-99 % fonai tampa 100 %.
- OBS serveris HTTP/1.1 (vienas ryšys puslapiui): su HTTP/1.0 kiekvienas kadras užimdavo naują Windows prievadą, po kelių
  minučių puslapiai nebeužsikraudavo.
- Nepatikrinta: tikras iRacing, tikra vaizdo plokštė.

## v0.9.2 — logotipai, Inputs slinkimas, LT raidės (2026-12-26)
- Logotipai iš github.com/filippofilip95/car-logos-dataset per `tools/build_logos.py` (ženklas be užrašo, tamsūs - šviesūs).
  StickPNG iš debesies nepasiekiamas. HPD, Ray, Williams rinkinyje nėra: HPD ir Williams kraštai išvalyti, Ray senas.
- Inputs: `InputsWidget._advance` - kreivė slenka pagal laikrodį (trupmeninis mėginys, 33 ms vėlavimas), stulpeliai iškart.
  Iki tol slinko po sveiką mėginį, kai ateidavo kadras. `sample_inputs` praleistus kadrus užpildo pagal SessionTime.
  Vietos paklaida demo režime: 4,4 ms -> 0,5 ms; su praleidžiamais kadrais 104 ms -> 9 ms.
- `_push_due`: kai rodomas sklandus valdiklis, kiti 10 Hz valdikliai piešiami po vieną kas 4 ms, ne visi iš karto.
- `win32.raise_reader_thread`: telemetrijos gija gauna aukštesnį prioritetą programos klasės viduje (Windows netikrinta).
- LT raidės: `decode_session` netinkamą UTF-8 baitą taiso vietoje. Iki tol dėl vieno tokio visas tekstas buvo skaitomas
  kaip cp1252 ir dingdavo „č“ (0x8D). Jau išsaugotuose varduose „Ä�“ po balsės - č; kitur nespėjama.

## v0.9.1 — stream overlay'ų dydis, chat dydis, Valkyrie (2026-12-24)
- Overlay'us scenoje: langelis = overlay'aus plotis (`custom[].lw`, be mastelio), aukštis pagal turinį. Puslapis
  `/w/<name>?fit=w` atmintinės nebeturi: mastelis = lango plotis / `max(lw, X-Min)`, dydį praneša `LTH_STREAM.overlaySize`.
  0.9.0 „didžiausias matytas dydis“ Studio ir OBS buvo skirtingas - iš čia neatitikimai ir augimas vienoje klasėje.
- `TableWidget.content_min_width` scenoje skaičiuoja visus pasirinktus stulpelius (`_all_cols`), ne tik dabar matomus.
- `ObsServer` raktas (name, demo, lw): Studio ir OBS turi savo valdiklius; nenaudojami ištrinami po `DROP_S`.
- `engine.js wBox`: kraštas, prie kurio langelis arčiau (viršus / apačia), stovi vietoje. Šoninės rankenėlės keičia `lw`.
- `StreamPackage._migrate_overlays`: seni langeliai be `lw` sumažinami iki to, kas juose matėsi.
- Stream Control chat dydis - ir stiliuje (lango qss perrašydavo šriftą). `brand_for` žiūri ir CarScreenName.
- `game_frame` jungiklis Stream Control ir Studio Live juostoje; tai eteris, todėl Undo jo nekeičia.
- 0.9.0 klaida: `restore()` eilutės galas buvo komentare - Undo / Redo nieko nerodė ir neišsaugojo.

## v0.9.0 — Šymkos sąrašas, viso kodo ir saugumo peržiūra (2026-12-24)
- OBS: `ObsConnection.fit_game` - žaidimo transformacija siunčiama tik per setup, pirmą kartą sužinojus dydį ir jam ar
  drobei pasikeitus (`obs_ws.game_fit` = [w, h, drobės w, h]); 0x0 (išjungtas šaltinis) = žinomas dydis. Kitos
  transformacijos ir enable - tik pasikeitus. `game_frame: "screen"` -> „LTH Screen“ (monitor_capture, pagrindinis
  monitorius pagal „@ 0,0“) Not in game / BRB rėme.
- Stream būsena: `goal`, `quality` (full/light/still), `game_frame`. `config.stream_live` - kas lieka tarp stream'ų.
  `goal.raised` iš Studio priimamas tik su nauju `raised_edit` (kad sena kopija nenutrintų aukos).
- Žiūrovai: Twitch (decapi) + YouTube (`updated_metadata`, chat gija kas 30 s), `viewers_by`.
- engine.js: `render(parts)` - atnaujinami tik pasikeitę elementai, iframe niekada neperkeliamas (persikrautų);
  vienas rAF ciklas, `pause()`, Live be kameros nieko nepiešia; ilgai laukia (long-poll) tik /stream/program.
- /w/<valdiklis>?fit=1: mastelis pagal didžiausią matytą dydį (`X-Rev` - iš naujo), `&z` + `X-Zoom` - ryškus vaizdas;
  valdiklis OBS'ui visada piešiamas loginiu dydžiu (ne Windows mastelio).
- Vėliavos: SessionTime praktika -> lenktynės prasideda nuo 0 - `FlagsWidget._seen` išvalomas; `PenaltyFilter` -
  juoda / DQ / meatball tik išbuvus 0.8 s. irsdk: perrašytas buferis kopijuojamas iš naujo.
- Sesijos YAML: `clean_yaml` (dvigubas kodavimas su prarastais baitais, valdymo simboliai) prieš skaitymą.
- Ratai žymimi `lap.saved / counted` (buvo id()). `lth_boot`: rollback tik jei failai jau judinti.
- Saugumas: GET tik Host 127.0.0.1 / localhost, be CORS, CSP `script-src-attr 'none'`; engine.js viskas per esc();
  share kodai be failų kelių, NaN, > 1 MB; `label()` - PlainText; .lthlap dydis tikrinamas prieš skaitant.
- Pašalintas nenaudojamas kodas (senas OverviewPage, library_pages, NavButton, 4 nepasiekiami vairai ir kt.).
- Nepatikrinta su tikru Windows / OBS / iRacing: monitor_capture sąrašas, YouTube skaičius, Studio CPU režimas.

## v0.8.9 — LTH Chat šaltinis, logotipas, slenkanti peržiūra (2026-12-22)
- „LTH Chat“: Streamlabs Chat Box nuoroda - atskiras OBS browser source chat rėmelio vietoje (rodomas, kai scenoje
  chat įjungtas); tvarka Alerts > Chat > Graphics. engine.js: chat - /w/chat valdiklis (Studio - &demo=1), su
  Streamlabs nuoroda puslapyje tik vietos žymė redaguojant. streampkg `_obs_links` perduoda abi nuorodas.
- Profilio kortelė: „Set your logo…“ (app_dir/avatar.png, 240 px, įtalpinta), „Remove logo“.
- Valdiklio puslapis: peržiūros stulpelis slenka kartu (tarpas `_stick` pagal slinktį, ne žemiau nustatymų).

## v0.8.8 — OBS centras ir sluoksniai, overlay'ų dydis (2026-12-22)
- „LTH Game“: platesnis už 16:9 šaltinis apkarpomas iš kairės ir dešinės iki 16:9 centro (triple - vidurinis
  monitorius, 21:9 ir 32:9 - centras), bounds scale inner per visą drobę; siauresni - tik įtalpinami.
- „LTH Graphics“ visada viršuje LTH Stream scenoje (tikrinama setup ir kiekviename sync).
- „LTH Alerts“: atskiras OBS browser source su Alert Box nuoroda, viršuje (Alerts > Graphics > kamera > capture);
  engine.js alertų nebepiešia. Nuorodos pakeitimas -> sync_obs -> SetInputSettings url.
- Vėliavos: naujas rinkinys (SVG -> 128x96 atlasas), `flags.scaled_flag` iš anksto sumažina iki ekrano pikselių.
- Studio: overlay'ams Scale slankiklis (100 % = programos piešiamas dydis, custom nw/nh), Live juostoje - / +.

## v0.8.7 — LTH overlay'ai stream scenose (2026-12-22)
- state.custom[scene] įrašas {id, w: <valdiklis>, name} + layout[scene][id].rect: engine piešia `.wbox` su
  iframe /w/<valdiklis>?fit=1 (Studio redaktoriuje &demo=1). /stream/widgets.json - sąrašas meniu.
- Studio: „+ Overlay“ (Edit) ir Live juosta „Overlays“ (įjungti / išjungti eteryje, pridėti į eterio sceną be undo).
  Dydis - tikras valdiklio kadras (/f/<v>.png?demo=1), ne didesnis nei 640x720.
- Be Alert Box nuorodos Studio nerodo tuščio ALERTS rėmelio (ir sluoksnių sąraše jo nėra).

## v0.8.6 — 40 temų, OBS capture, Šymkos feedback (2026-12-22)
- 40 naujų shader temų (scene3d.js FRAG SET A-D; themes.js; engine.js glIdea("shader")), kategorijos Retro, Pop,
  Tech, Space, Nature, Abstract.
- OBS: „LTH iRacing UI“ (window_capture, iRacingUI.exe, WGC) Starting/BRB žaidimo rėmelyje; „LTH Game“
  (game_capture, iRacingSim64DX11.exe) Live per visą ekraną; senas „LTH Screen“ paliekamas, bet išjungiamas.
- engine.js: spalvų keitimas Edit režime - `ideaRebuild` (anksčiau atidėdavo be galo).
- OFF statusas tik po OFF_MIN_S = 0.8 s (engine.off_since). Rejoin: medžiagos 15-25 (be grasscrete/astroturf),
  ant žolės/žvyro ≥ 0.5 s ir < 75 % įprasto greičio.
- iso_for: nežinoma žyma -> "global" (procedūrinė gaublio vėliava flags._global_flag); vėliavos apkarpomos stulpeliu.

## v0.8.5 — patikros pataisymai (2026-12-21)
- Studio: undo/redo nekeičia scene/countdown (eteris); Live pakeitimai be undo žingsnio; Ctrl+Z Live režime ignoruojamas;
  countdown mygtukai kuriami vieną kartą; redaktoriaus kamera Live režime išjungta (LTH_NO_CAM), kad OBS turėtų kamerą.
- Streamlabs: tikslūs šablonai (alert-box/vN/<žetonas>, widgets/frame/alertbox, (widgets/)chat-box(/vN)/<žetonas>),
  `clean_widget_url` (tarpai, kabutės, http->https, twitchalerts.com). Klaidos tekstas ir Settings laukuose.
- Kopijos: instance.json rašomas iškart gavus mutex; kito aplanko procesas be įrašo tikrinamas pagal disko versiją;
  Store (WindowsApps) neliečiamas; pid tikrinamas kartu su aplanku; laukiama tik jei kas nors uždaromas tvarkingai.

## v0.8.4 — Studio tik programoje, kamera (2026-12-21)
- /stream/studio reikalauja `?k=<ObsServer.studio_key>` (naujas kiekvieną paleidimą) - naršyklei 403. Nebėra
  „Open studio“ naršyklėje. Studio vaizdas: `make_view(..., camera=True)` - leidžiama tik MediaVideoCapture
  http://127.0.0.1 puslapiui. Dvigubo vaizdo klaida: pirmas WebEngine vaizdas perkuria langą (hide/show) ->
  `_ensure_view` pakartotinai; dabar `_making` sargas.
- Kamera: deviceId skiriasi kiekvienoje naršyklėje (Chrome / Qt / OBS CEF) -> saugomas ir `camera.device_name`,
  `pickDevice()` randa pagal vardą. ?preview=1 (Stream Control) kameros neatidaro. OBS puslapis (window.obsstudio)
  praneša klaidą per /stream/devices {error, obs:true} -> `pkg.obs_camera_error` (live.json, Stream skirtukas).
- Studio Live režimas (numatytas): /stream/program?preview=1 peržiūra, scenų mygtukai keičia eterį, countdown
  antraštėje, dešinėje chat + įvykiai, apačioje skaičiai - iš /stream/feed.json (`StreamPackage.feed`, UI gijoje).
  Edit - redaktorius. Streamlabs nuorodos tikrinamos (`slWidget`: alert-box / chat-box + ilgas žetonas, ne dashboard).
- Start OBS, kai OBS veikia: `obslaunch.restart_obs` (taskkill be /F, laukia iki 20 s, paleidžia su FLAG).

## v0.8.3 — senos kopijos nebeperima paleidimo (2026-12-21)
- Priežastis: 0.4.0 pirmą kartą paleista įrašė Run raktą į savo aplanką (Downloads\LTH-Overlays-0.4.0-win64);
  vėlesnės kopijos jo neperrašydavo. Windows paleidžia seną kopiją, nauja randa mutex'ą ir parodo senąją.
- `app.fix_autostart`: Run rodo į kitą kopiją, kurios versija žemesnė ar aplanko nebėra -> perrašoma į šią.
- `app.take_over`: antras paleidimas (ne --autostart) randa pythonw.exe procesus iš LTH diegimų
  (`win32.lth_processes`), senesnes kopijas uždaro: 0.8.3+ - pranešimu „LTHOverlays.Quit“ (wParam = pid),
  senesnes - TerminateProcess. `instance.json` (pid, aplankas, versija) - kuri kopija veikia.

## v0.8.2 — 0.8.1 per atnaujinimą, Studio variklis atskirai (2026-12-21)
- Qt WebEngine nebeįeina į runtime žymę: išleidime `runtime-base: <py-qt>`; senos programos (0.8.0/0.8.1) skaito tik
  `runtime:`, todėl kol bazė `py3.13.18-qt6.12.0`, ta eilutė nerašoma (build_dist `LEGACY_RUNTIME`) ir abi atsinaujina
  mažu zip. Bazei pasikeitus `runtime:` vėl rašoma -> seniems pilnas atsisiuntimas.
- Variklis: `LTH-Overlays-webengine-<runtime>.zip` (+ .sha256, WEB_KEEP failai). Stream > Studio > Download ->
  updater.download_engine() -> pending.json `addon` -> paleidžiant lth_boot.apply_addon() išskleidžia į
  python/Lib/site-packages/PySide6 (pirma į python/_addon, QtWebEngineWidgets/QtQuick perkeliami paskutiniai).

## v0.8.1 — Studio programoje, Stream Control (2026-12-21)
- `webview.py` (QtWebEngine, off-the-record profilis, leidimai atmesti; QtQuick importuojamas prieš WebEngine, kitaip
  WheelGuard + WebEngine = segfault), Stream tabas: Studio | Settings. `control/stream_control.py`: ekranai 1-5,
  countdown, OBS būsena, chat (chat hub), Streamlabs įvykiai (StreamPackage.events), preview.
- Paketas: PySide6-Addons + PySide6-WebEngine 6.12 (atrinkti failai), runtime `...-web` -> pilnas atsisiuntimas.
- Neutralūs numatytieji (Your Channel, placeholder-logo.png); temose ME vietoj LTH.

## v0.8.0 — Stream paketas (2026-12-21)
- `lth_overlays/data/stream/`: scene.html + engine.js (68 temos themes.js, 2D canvas + WebGL scene3d.js/lth3d.js),
  studio.html (naršyklės redaktorius), CONTRACT.md (būsena, maršrutai, POST). /stream/program seka state.scene.
- `streampkg.py` (būsena, long-poll, Streamlabs socket, logo/media įkėlimai), `obsws.py` (OBS websocket v5,
  vienos scenos „LTH Stream“ setup: LTH Screen + LTH Camera + LTH Graphics, sinchronizacija pagal sceną),
  `obslaunch.py` (OBS su --enable-media-stream), `wsclient.py`. POST apsauga: X-LTH-Studio, Host/Origin.
- Nepatikrinta su tikru OBS/Windows: monitor_capture numatytieji, kamera per --enable-media-stream, 3D greitis.

## v0.7.8 — Šymkos feedback
- Radar style "led" (`_paint_led_tiles`). Frame: `CarIdxTrackSurfaceMaterial`, `PlayerState.surface`.
- Rejoin: off = status off arba paviršius 16..28; lėtumas lyginamas su mano įprastu greičiu toje vietoje (200 dalių).

## v0.7.7 — `Snapshot.driver_name` (DriverInfo.DriverCarIdx) profiliui; `is_me` = kameros mašina žiūrint

## v0.7.6 — feedback po 0.7.5 (2026-12-18)
- Packet loss: `engine.ofs/ofs_t` rodomos pozicijos išlyginimas (SMOOTH_MAX_M 120 m, SMOOTH_TAU_S 0.6), mažas šuolis
  atgal (< LAG_BACK_M) nebenulina greičio.
- Gridas: `SessionModel.grid` (QualifyResultsInfo, Position nuo 0; atsarginis - kvalifikacijos rezultatai),
  standings iki STATE_RACING rikiuojami pagal jį.
- Radar: FAST_CAPABLE, `_live()` iš CarIdxLapDistPct kas kadrą + išlyginimas 0.1 s.
- Minimal look nebeverčia opacity į 0. Vairo nuotrauka telpa į wsz pagal įstrižainę.

## v0.7.5 — `repair()` taikomas ir gyvam sesijos YAML (iRacing siunčia dvigubai užkoduotus vardus net UTF-8 faile)

## v0.7.4 — vairų nuotraukos kartu su programa (data/wheels, 440 px, 256 sp., ~1.1 MB); `wheel_files()` = data/wheels + %APPDATA% (pirmenybė)

## 0.000000 v0.7.3 — History, vairai, mažiau teksto (2026-12-16)
- `control/history_page.py` (HistoryPage vietoj Records): grynos f-jos `history_stats` ir kt., grafikai QPainter.
  session.json: `irating`, `license`, `track_m`, `series_id` (iš `recorder.meta`).
- Inputs: `wheel_style` (auto / file:<vardas> iš %APPDATA%\\LTH Overlays\\wheels / 4 nupiešti), `gear_pos`
  (wheel / box po ABS / off). Nuotraukos repo nededamos (tik vartotojo PC).
- Widgets: `registry.sort_specs` (main / az / cat), `MAIN_WIDGETS`.
- Tekstai sutrumpinti visur (registry aprašymai, help, Control Center).
- Peržiūros taisymai: `_eta_to` riba d*best*1.15, šešėlio spalva pagal pritaikytą tekstą, demo žemėlapis
  `laps_used=REFINE_LAPS`, trackmap nekeičia geresnio, `repair_text` nespėja prarasto baito, sessions `_counted`.

## 0.00000 v0.7.2 — 0.7.0 išsaugotų vardų taisymas
- `irsdk.repair_text/repair`: „Å½iÅ«raitis“ -> „Žiūraitis“ (cp1252->UTF-8 atgal, „Ä\ufffd“ = č),
  taikoma config.json, sessions/*/session.json, pb.json, .lthlap meta įkėlimui. Atnaujinimų patikra kas 2 h.
- Overview statistika be „Record my laps“: `LapRecorder.enabled=False` vis tiek matuoja ratus (be pėdsakų),
  `SessionStore.observe(files=...)` visada rašo session.json (`traces` žymė; Telemetry rodo tik su pėdsakais).

## 0.0000 v0.7.1 — klaidų taisymai ir QoL (2026-12-16)
- Sesijos YAML: `irsdk.decode_session` (UTF-8, atsarginis cp1252) — LT raidės varduose.
- Relative: `engine.REL_N = 15`, `RelRow.delta_lap` (delta imama kartą per ratą, `delta_mode` lap/live),
  `RelRow.eta` (`_eta_to`: kito automobilio ankstesnio rato segmento laikai) — Rejoin indikatoriui.
- Standings `_select`: eilučių skaičius pastovus (langas plečiamas, kai esi P1 / paskutinis). Team stulpelis.
- Track map: `trackmap.REFINE_LAPS = 5`, ratų mediana (2 ratai - lygesnis), seni 1 rato žemėlapiai pasitaiso.
- Skaitomumas: `theme.fit_contrast` (WCAG, tekstas >= 7), visada aštrus tekstas (full hinting, pixel snap),
  `window.shape_inset()` nuožulnioms temoms, `minimal` nustatymas.
- Logotipai: 11 iš Wikimedia Commons SVG (192 px), kiti be kreminio krašto; šviesiose temose tamsi plokštelė.

## 0.000 v0.7.0 — GitHub atnaujinimai, kopijos, Šymkos atsiliepimai
- Atnaujinimai: `lth_overlays/updater.py` (GitHub Releases API, `data/update.json` -> repo), `lth_boot.py`
  (pritaiko zip prieš importą, `_prev` atsarginė, rollback), `run.py` atnaujinimų metu nekeičiamas.
  Build: `*-update.zip` + `.sha256`, `runtime.txt` (py+qt žymė; skiriasi -> reikia pilno zip).
  `.github/workflows/release.yml` (tag v* -> testai -> build -> Release). Instrukcija: docs/GITHUB-RELEASES.md.
- Valdiklių kopijos: `registry.add_copy/remove_copy`, `config.data["copies"]`, dinaminė klasė su NAME.
- Setups funkcija ištrinta (vartotojo sprendimas).
- CPU: `_BgWorker` (rato failai fone), `_spike_check` -> perf_spikes.log, `gc.freeze()` po ~20 s,
  `win32.set_low_priority` (config `low_priority`, numatyta True).

## 0.00 v0.6.2–0.6.3 — Dashboard ir naujas Control Center (GoFast stilius, A variantas)
- 0.6.2: Overview dashboard (`control/overview_page.py`, `sessions.stats`), Records, Setups (`setups.py`),
  automatinis sesijų saugojimas (`sessions.py`), pranešimai (`ctx.notify`), telemetrijos zoom, GT3 vairas.
- 0.6.3: Control Center apvalkalas perdarytas: viršutinė juosta su „piliulėmis“ (`NAV_MAIN`),
  krumpliaračio meniu (`NAV_MORE` + Quit), varpelis (`ctx.notifications`), profilio „chip'as“ (vardas iš iRacing,
  `config.data["driver_name"]`), apatinė būsenos juosta (CPU/RAM, Edit layout su klavišų kepurėlėmis,
  „Overlays on“ = `toggle_hide_all`). Šoninio meniu nebėra. Puslapio antraštė įdedama į puslapio turinį
  (`_show`), `OWN_HEAD = True` puslapiai jos negauna. Siauram langui `_fit_topnav` glaudina juostą 4 lygiais.
- 0.6.4: Appearance perkeltas į pagrindinį meniu (apvadas `hl`, kol neatidarytas, `seen_appearance`),
  Setups ir Stream - po krumpliaračiu. Overview trasa: `data/tracks/spa.json` (bacinger/f1-circuits, MIT;
  400 taškų pagal laikrodžio rodyklę nuo boksų tiesiosios + GT3 laiko profilis, simuliuotas ratas 2:17).
  Po važiavimo - paskutinė trasa iš `maps/`, taškas važiuoja geriausio rato (`_best_lap`) tempu; važiuojant -
  tikra `player.lap_pct`. `TrackGlow` piešia kontūrą į pixmap, 30 fps tik matomas, ~0.4 ms kadrui.
- Vartotojas atmetė „Pit wall“ (B) variantą — laikomės A (GoFast-like, bet ne kopija).

## 0.0a v0.6.1 — pataisymai po pirmo bandymo

- **Standings practice / qualify:**
  - iRacing grįžus į garažą nunulina `CarIdxBestLapTime`, `LastLapTime` ir `LapCompleted`;
  - variklis laiko geriausias matytas reikšmes (`best_seen`, `last_seen`, `laps_seen`) ir naudoja YAML `FastestTime`.
- **Telemetrija:** `LapRecorder.set_session` nebenutraukia rato kiekvieno YAML atnaujinimo metu.
- **Avarijos pataisymas:**
  - automatinis GC išjungtas, `gc.collect` vyksta UI gijoje kas 1 s;
  - priežastis: GC kitoje gijoje (OBS, chat) naikino Qt langus, ir programa lūždavo.
- **CPU:**
  - `ctx.idle` (stovint greitas kelias 12 Hz);
  - Eco `fps_cap`;
  - kontūras talpykloje;
  - track map taškai kaip sprite;
  - Inputs nepiešia, kai niekas nesikeičia;
  - Lap timer 10 Hz;
  - track map 30 fps;
  - telemetrijos 30 Hz kadrai tik vairuojant;
  - Performance puslapyje matyti, kiek CPU naudoja kiekvienas valdiklis.
  - 10 valdiklių rinkinys: 25,8 % → 15,7 % vieno branduolio (sandbox).
- **Fuel strategy** (`car.fuel_plan`, testai su rankiniu skaičiavimu):
  - laiko lenktynių likę ratai pagal bendro lyderio tempą (`laps.laps_left_timed`);
  - kuras per ratą be geltonų ratų (`clean_fuel_avg`);
  - tempas skaičiuojamas iš paskutinių švarių ratų medianos.
- **Relative:** stulpeliai Last ir Best; stulpelių antraštės įjungtos numatytai (config v8 migracija).
- **Mėlynos vėliavos:**
  - mėlynos eilutės ir žiedai žemėlapyje;
  - kitų mašinų mėlyna slopinama per pace ir pirmas 10 s;
  - draugų spalvos žemėlapyje.
- **Inputs:** ABS lemputė.
- **Telemetrija (UI):**
  - atskiri Throttle ir Brake grafikai, kiekvienas ratas savo spalva, didesni tarpai;
  - `TrackMini` žemėlapis su žymekliu ir žalia / raudona spalva pagal tai, kur B laimi / pralaimi;
  - `.lthlap` dabar su trasos kontūru.
- **OBS:** nuoroda valdiklio puslapyje.
- **Antivirusai:**
  - „Start with Windows“ tik su sutikimu tutorialo pabaigoje;
  - MSIX paruoštas Store (StartupTask su `--autostart`, LTH logotipai, versija iš `VERSION`);
  - `win32.is_packaged()`.

## 0.0 v0.6.0 — kas padaryta

Tyrimas: `docs/archive/research-v0.6.md` (RaceLab, irDashies, iOverlay, Kapps, bendruomenės nuomonė).

- **Standings / Relative** (`widgets/table.py`, `relative.py`, `standings.py`):
  - vėliavos (FlairID → ISO, `lth_timing/countries.py`; sprite `data/flags` 128x96, hampusborgos/country-flags, public domain, `tools/build_flags.py`);
  - licencijos spalva iš `LicColor`, mašinos modelis, statuso ženkliukai (`CarIdxSessionFlags`);
  - header / footer juostos (`INFO_ITEMS`, laukas "items" su tvarka);
  - vėliavos kontūras, tankis, eilučių stilius, stulpelių antraštės (`column_header`);
  - iRating prognozė (`lth_timing/laps.py` `project_irating`, stulpelis `irchange`, header `ir_proj`);
  - tušti stulpeliai susitraukia (`COLLAPSIBLE`).
- **Kontūras** visiems valdikliams: `config["outline"]` + valdiklio `outline_mode`; `window._paint_outline()` (kai `_drew_bg`).
- **Inputs**: greitis, pavara, vairas, %.
- **Pit commands** (`race.PitCommandsWidget`, `INTERACTIVE`): `win32.pit_command` (IRSDK_BROADCASTMSG).
- **Track map**: greitas kelias 30/60 fps + statinis sluoksnis talpykloje. **Flat track map** (`FlatMapWidget`).
- **Šriftai**: +14 (33 iš viso, grupė „Modern“); VF šriftams nustatoma `wght` ašis (`theme.Fonts._font`). Visi turi LT raides ir `tnum`.
- **Lenktynių funkcijos**:
  - Lap timer + PB (`lth_overlays/pb.py`, `pb.json`);
  - Sectors (`laps.SectorTracker`, `snap.my_sectors`);
  - Overtake alert ir Rejoin (`widgets/alerts.py`);
  - incidentų limitas iš `WeekendOptions.IncidentLimit` (`snap.incident_limit`).
- **OBS** (`lth_overlays/obs.py`):
  - `ThreadingHTTPServer` tik 127.0.0.1:8399; kadrai piešiami UI gijoje atskiromis kopijomis (`obs_mode`), tik kol OBS prašo;
  - URL: `/w/<valdiklis>`, `/layout?screen=N`, `?demo=1`; Control Center → Stream.
- **Chat** (`lth_overlays/chat.py`, `widgets/chat.py`):
  - Twitch anoniminis IRC;
  - YouTube per vidinį live_chat API (be rakto, gali lūžti);
  - gijos sustoja po 30 s be skaitymo; moderacijos ištrynimai gerbiami.
- **Drivers** puslapis (`control/drivers_page.py`): žymos (Friend / Teammate / Rival / Careful / Fast) su spalva → `config["friends"]`.
- **Hotkey'ai** kiekvienam valdikliui (`widget:<name>`) ir „Next profile“; `app._hotkey_actions()`.
- **Matomumas pagal sesiją**: laukas `sessions` (checks). Config v7 migruoja `race_only`.
- **Garage cover** (`widgets/cover.py`).
- **Telemetrija** (`lth_timing/telemetry.py`, `control/telemetry_page.py`):
  - `LapRecorder` engine gijoje: tik savo mašina, 30/60 Hz;
  - ratas perskaičiuojamas į atstumo tinklelį (~2 m);
  - `.lthlap` = zip (meta.json + npz be pickle);
  - geriausias ratas automatiškai `%APPDATA%\LTH Overlays\laps`;
  - sesijos ataskaita, A/B palyginimas su delta, importas / eksportas, CSV.
- Testai: 66 (14 naujų `tests/test_v06.py`).
- Našumas:
  - 3 numatyti valdikliai ~6–7 % vieno branduolio (sandbox, programinis piešimas);
  - Track map 60 fps prideda ~9 %, todėl numatyta 30 fps.

**Patikrinti Windows'e:**
- pit komandų mygtukai trasoje;
- OBS Browser Source permatomumas;
- Twitch / YouTube chat su tikru kanalu;
- `.lthlap` importas iš draugo;
- per-widget hotkey'ai;
- vėliavų / licencijų spalvos su tikrais duomenimis.

## 0.1 v0.4.0 — kas padaryta (ant live 0.3.1)

Bazė: draugo live `LTH-Overlays-0_3_1-win64.zip` (visi jo pataisymai palikti). Viskas angliškai UI.

- **Control Center** (`lth_overlays/control/`): modernus SaaS stiliaus langas (Inter šriftas, tamsi tema, LTH auksinė spalva). Puslapiai: Overview, Widgets (katalogas su gyvomis miniatiūromis, paieška, kategorijos), valdiklio puslapis (schema → forma, X/Y/W/H, gyva peržiūra, Reset), **Layout** (visas ekranas sumažintas: tempti, keisti dydį kampu / kraštais, rodyklės, prilipimas, inspektorius), Profiles (naujas / pervadinti / dublikuoti / eksportas / importas / trinti, auto perjungimas, tema lygai / serijai), Appearance (temos, šriftai su pavyzdžiu, spalvų perrašymai, klasių spalvos), Hotkeys (keičiami, rodo ar užregistruota), General, Performance (grafikai), Diagnostics, About. Uždarius lieka tray'uje; paleidus ranka atsidaro; antras paleidimas atidaro jau veikiančios programos langą.
- **Registras** `lth_overlays/registry.py`: vienas tiesos šaltinis (26 valdikliai, laukai, numatytos reikšmės, atnaujinimo dažnis). Naujas valdiklis = klasė + vienas `WidgetSpec`.
- **Dydis**: aukštis keičiamas tempiant viršų / apačią (lentelės rodo tiek eilučių, kiek telpa), kampai - proporcingas mastelis, kraštai - plotis, dvigubas spustelėjimas - automatinis aukštis.
- **Standings**: tavo klasė pagal filtrą (visi / top N + aplink / aplink), kitos klasės - top 3 (`other_classes_n`, 0 = paslėpti). Mažinant aukštį pirma trumpinamos kitos klasės, tavo eilutė lieka visada.
- **Nauji valdikliai (21)**: Battle analysis, Lap history, Delta bar, Session (SOF), Flags, Radar, Pit helper, Pit window (išmatuotas pit loss + kur išvažiuosi), Incidents, Stint, Formation, Radio, Fuel, Dash, Inputs (60 Hz tik kai įjungtas), G-force, Tyres, Car setting changes, Engine warnings, Track map (įrašomas iš pirmo švaraus rato, saugomas `%APPDATA%\LTH Overlays\maps`), Connection. Visi numatytai išjungti.
- **Autostart**: vietoj `.vbs` Startup aplanke dabar standartinis `HKCU\...\Run` įrašas (`--autostart`); senas `.vbs` automatiškai ištrinamas ir perkeliamas.
- **Karštieji klavišai**: Ctrl+Shift+E (redagavimas), Ctrl+Shift+H (paslėpti viską), keičiami.
- **Config v5**: seni failai migruojami, nauji laukai ateina per `_merge`.
- Testai: 34 (15 seni + 19 nauji: registras, migracija, standings klasės / aukštis, žaidėjo duomenys, SOF, track map, visų valdiklių piešimas, Control Center, Layout tempimas pele).
- Našumas: 3 numatyti valdikliai - kaip 0.3.1 (v0.4 priedai variklyje ~0,1 % branduolio); SOF / battle / pit skaičiuojami ~2 Hz kartu su standings.
- Paleidiklis (.exe) nepakeistas (tas pats failas kaip 0.3.1, kad neprarastų SmartScreen reputacijos). Į paketą pridėtas Qt6Svg (ikonoms).

**Dar patikrinti Windows'e (sandbox'e neįmanoma):** karštųjų klavišų perregistravimas, `HKCU Run` įrašas ir `.vbs` migracija, antro paleidimo žinutė, Track map krypties ženklas (jei trasa veidrodinė - Mirror / Rotate valdiklio nustatymuose), Tyres duomenų atnaujinimas trasoje, Radar su tikru `CarLeftRight`, `dc*` pavadinimai skirtingoms mašinoms.

---
