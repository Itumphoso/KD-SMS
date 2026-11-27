# KD SMS

KD SMS is a small Windows 10/11 desktop client for reading and sending SMS through a laptop's cellular modem and physical SIM. It includes a preview UI, a SQLite message store, a Windows WinRT SMS backend, optional COM-port diagnostics, and native toast notifications.

## Setup

Use 64-bit Python on Windows (Python 3.10+ recommended):

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Run the UI without accessing the modem:

```powershell
python main.py --preview
```

Try WinRT connection and, if it is blocked, collect read-only serial/AT diagnostics:

```powershell
python main.py --diagnostic
```

The SQLite database is created as `kd_sms.db` in the current working directory. Serial diagnostics search available COM ports using `AT+CMGF=1` and `AT+CMGL="ALL"`; many WWAN modem ports do not expose SMS commands, so an empty result is not proof the modem is unavailable.

## MSIX packaging (local testing)

Install the Windows 10/11 SDK, enable PowerShell script execution as appropriate for your environment, then run from the project root:

```powershell
.\packaging\build_msix.ps1
```

The script installs Python dependencies, builds a full-trust executable with PyInstaller, creates a self-signed test certificate, packs/signs the MSIX, trusts the certificate for the current user, and installs the package. For production distribution, replace the local test certificate and align the manifest publisher with your signing certificate.

**Important capability limitation:** unpackaged desktop Python applications are not granted `SmsDevice2` access simply because a manifest is present. `cellularMessaging` is a restricted capability; declaring it and self-signing/installing locally does not guarantee Windows will authorize the app. Approval, Windows edition/policy support, and/or OEM/operator restrictions may apply. If the OS continues to return Access Denied, use the app's preview/diagnostic modes and consult current Microsoft capability authorization guidance. No signing key or device permissions are bypassed by this project.

## Notes

- Incoming events and long-running WinRT operations are handled outside Tk's UI thread.
- The first launch may show `Access Denied - Needs MSIX`; this is an OS capability restriction, not necessarily a modem fault.
- Message de-duplication uses a SHA-256 hash of sender/recipient, body, timestamp, and direction.
