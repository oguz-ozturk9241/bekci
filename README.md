# Bekçi: a local security assistant that learns what "normal" looks like

**Bekçi** ("watchman" in Turkish) is an experimental, privacy-first security assistant for Windows. It learns the normal state of a computer, watches the ways something new can get in, and shows the owner anything unusual in a local web panel, with an explanation. The owner always makes the final decision.

It runs alongside Windows Defender. It does not replace it.

## Design principles

Bekçi is built around a strict rule set ([KURALLAR.md](KURALLAR.md)). It **never**:

- closes programs, deletes files or blocks devices or connections without asking,
- reads documents, passwords, messages or page contents,
- sends the owner's data to the internet,
- downloads anything without the owner's approval,
- learns an unapproved behavior as "normal",
- changes Windows Defender or other security settings.

The control panel is served only on `127.0.0.1` and protected with a per-session token.

## What it watches

| Module | File | What it does |
|---|---|---|
| Entry points | [`kapilar.py`](kapilar.py) | Inventories connected devices and drives. The first scan becomes the baseline; anything new is shown for approval. |
| Behavior | [`davranis.py`](davranis.py) | Looks for persistence (startup entries, scheduled tasks, services), suspicious process chains such as a document app launching a shell or obfuscated PowerShell, and mass changes to program files. |
| Network | [`internet.py`](internet.py) | Shows which program connects where and checks addresses against the [abuse.ch Feodo Tracker](https://feodotracker.abuse.ch/) blocklist, downloaded only after the owner approves it. |
| New executables | [`dosya_kapisi.py`](dosya_kapisi.py), [`dosya_model.py`](dosya_model.py) | New `.exe`/`.dll` files in Downloads or on USB drives are scored by a neural network in a separate, time-limited process. A corrupt file can only crash that process, not Bekçi. |
| PE reader | [`pe_oku.py`](pe_oku.py) | Converts a Windows executable into EMBER-compatible features with [LIEF](https://lief.re/), read-only, without executing it. |

## The model factory

The [`fabrika/`](fabrika) ("factory") folder is a step-by-step pipeline that trains the malware classifier on the public [EMBER 2018](https://github.com/elastic/ember) dataset (2,381 features per file):

1. **01–03:** extract the archive, inspect the records and turn each one into a feature vector
2. **04, 06:** train feed-forward neural networks in PyTorch (2381 → 256 → 64 → 1, then a deeper network with BatchNorm, Dropout and a decaying learning rate)
3. **05, 10:** benchmark against LightGBM gradient-boosted trees at the same false-positive rate
4. **07–09:** time-ordered training and error analysis by malware family, then family-balanced retraining
5. **11–12:** check that the PE reader matches EMBER's feature format, and measure false alarms on Windows' own clean binaries

Thresholds and the best epoch are chosen on separate validation data. The test set is used once, at the end.

## Requirements

- Windows 10/11
- Python 3.10+
- `psutil`, `numpy`, `torch`, `lief`, `scikit-learn`, `lightgbm` (see [requirements.txt](requirements.txt))

## Running

```powershell
python -m venv $HOME\.bekci\venv
& $HOME\.bekci\venv\Scripts\pip install -r requirements.txt
& $HOME\.bekci\venv\Scripts\python bekci.py
```

Or double-click `baslat.bat` once the environment exists. The panel opens at `http://127.0.0.1:8765/`. Data is stored in `~/.bekci` (change it with `BEKCI_VERI`, and the port with `BEKCI_PORT`).

The trained model is not included. Run the `fabrika` pipeline to produce it.

## Status

This is an early, experimental release, and its results are not a final verdict. Code comments and the user interface are in Turkish.

## License

[MIT](LICENSE)
