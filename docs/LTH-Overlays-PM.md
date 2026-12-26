# LTH Overlays — dabartinė būklė ir taisyklės

Atnaujinta: 2026-12-26 · Versija: **0.10.1**

LTH bendruomenės iRacing overlay paketas (neparduodamas). Svarbiausia: tikslūs gap'ai, kurie nešokinėja, ir stream
įrankiai vienoje programoje. Ką davė kiekviena versija - `docs/archive/versijos.md`; pradinis planas -
`docs/archive/planas-0.1.md` (tik istorijai).

## 1. Nepažeidžiamos taisyklės

- **Programa negali pakenkti kompiuteriui.** Viskas, kas naudoja atmintį, diską, tinklą ar vaizdo plokštę, turi ribą
  `lth_overlays/guard.py`. Pajutus bėdą, programa užsidaro pati.
- Sąsaja tik angliška, trumpa ir žmogiška. Kodo komentarai ir dokumentai - lietuviški.
- Overlay langai visada virš iRacing, pelė eina kiaurai, fokuso nepaima (`win32.py`).
- Antivirusai: jokio PyInstaller one-file, UPX, klaviatūros kabliukų, admin teisių, `shell=True`. `.exe` ir ikonos nekeisti.
- iRacing atmintis tik skaitoma. Žaidimui siunčiamos tik pit komandos, kurias žmogus paspaudė pats.
- Studio veikia tik programos lange, ne naršyklėje.
- Slapti dalykai (Streamlabs, OBS slaptažodis, komandos kodas) niekada nerodomi ekrane, žurnale ir scenų būsenoje.
- Vartotojo nustatymai po atnaujinimo išlieka. Keičiant formatą - `CONFIG_VERSION` ir testas su sena konfigūracija.

## 2. Kodo žemėlapis

| Kur | Kas |
| --- | --- |
| `lth_timing/` | Variklis be Qt: `engine.py` (gap'ai, standings, relative), `player.py` (mano mašina, kuras), `sessioninfo.py` (sesijos YAML), `irsdk.py` (atminties skaitymas), `stintplan.py`, `rain_tips.py`, `telemetry.py`, `sim.py` (simuliuotos lenktynės) |
| `lth_overlays/app.py`, `window.py`, `widgets/` | Programa, bazinis langas, visi overlay'ai |
| `lth_overlays/registry.py` | Visų overlay'ų sąrašas ir nustatymai. Formos sukuriamos iš jo |
| `lth_overlays/theme.py` | Temos, šriftai, kontrastas, spalvos daltonikams |
| `lth_overlays/control/` | Control Center puslapiai |
| `lth_overlays/obs.py`, `streampkg.py`, `studioshare.py`, `obsws.py`, `chat.py`, `data/stream/` | OBS serveris, stream scenos, OBS valdymas, chatas, Studio |
| `team.py`, `teamlink.py`, `control/team_page.py` | Komandos kuras ir stintų planas (šifruota, per viešą arba savo MQTT serverį) |
| `phone.py`, `phone_page.py`, `lan.py`, `qr.py` | Vaizdas telefone ar planšetėje tame pačiame tinkle |
| `guard.py`, `lth_boot.py`, `updater.py` | Ribos, saugus režimas, atnaujinimai ir grįžimas prie senos versijos |
| `config.py`, `pb.py`, `fuelmem.py`, `sessions.py`, `files.py` | Kas saugoma `%APPDATA%\LTH Overlays` |

### Gap'ai (principo nekeisti)

- Ratas padalintas į taškus kas ~50 m. `gap = kada B kirto tašką X − kada A kirto tą patį tašką X`.
- Neperduodama mašina: naudojami tik tikri pozicijos pokyčiai, rodomas skaičius keičiasi ne greičiau nei 3 s/s.
- Boksuose ar stovint sugaištas laikas iš gap'o atimamas.
- Atstumas niekada neverčiamas laiku pagal vidutinį greitį.

## 3. Našumas

- Skaičiuojama variklio gijoje arba `content_key`, **ne** piešiant. Perpiešiama tik pasikeitus rodomam tekstui.
- Išjungtas overlay'us nieko nekainuoja. Tekstas - tik per `draw_text`.
- 10 overlay'ų turi tilpti į ~125 MB ir ketvirtį lėto branduolio.

## 4. Testai ir leidimas

- `python -m pytest -q` (Linux arba Windows), `ruff check --select F,E9 .`
- `python run.py --demo` - simuliuotos lenktynės; `--replay įrašas.npz` - tikros sesijos įrašas.
- Kiekvienas push: testai Linux ir Windows, supakuota programa paleidžiama tikrame Windows (`tools/smoke_windows.py`).
- Leidimas: `VERSION` faile `lth_timing/__init__.py`, skyrius „New in …“ faile `packaging/README.txt`, tada
  Actions > Release. Publikuojamas būtent patikrintas paketas. Plačiau - `docs/GITHUB-RELEASES.md`.

## 5. Ko testai nemato - tikrinti tikrame iRacing

- [ ] Pit komandos, mėlyna vėliava, padangų mišiniai, rodmenys po finišo
- [ ] iRacing FPS su overlay'ais ir tikra vaizdo plokšte
- [ ] Kelių valandų stream'as su OBS, kamera ir Streamlabs
- [ ] Komandos kuras per tikrą komandinę lenktynę (du kompiuteriai, skirtingi tinklai)
- [ ] Telefonas: iPhone Safari ir Android Chrome tame pačiame Wi-Fi
- [ ] Trys monitoriai, 49 colių ekranas

## 6. Laukia savininko sprendimo

- LICENSE failas: kodas viešas, bet leidimas juo naudotis nenurodytas
- Vairų nuotraukų šaltinis (`data/wheels`)
- GitHub: 2FA su passkey ir apsaugotos versijų žymės (`v*`)
- Atnaujinimų pasirašymas raktu, laikomu ne GitHub'e; slaptažodžių šifravimas (DPAPI)
