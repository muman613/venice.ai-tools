# Venice AI API Keyring

The shared credential manager stores one Venice API key using the secure
credential provider on the computer. Every Venice application uses the same
selected source, and secure storage mode requires a successful unlock before a
locked credential can be retrieved.

| Platform | Credential provider | Unlock mechanism |
| --- | --- | --- |
| Linux | Dedicated GNOME Keyring collection via SecretStorage | Keyring password in the Secret Service prompt |
| Windows | Windows Credential Manager | Separate Venice passphrase in the Windows credential dialog |
| macOS | Dedicated macOS Keychain | Keychain password in the Keychain Services prompt |

## Install and start the keyring manager

Install the Python dependencies from the repository's shared `requirements.txt`
inside the same virtual environment used by the Venice tools. The Linux
[suite installer](../README.md#installation) creates this environment and an
application-menu shortcut for **Venice AI API Keyring**.

On Ubuntu or Debian, install GNOME Keyring and Passwords and Keys (Seahorse) if
they are missing:

```bash
sudo apt install gnome-keyring seahorse
```

Windows uses the installed pywin32 and cryptography packages. macOS uses the
system's Keychain Services in Security.framework. The credential manager can run
from a source checkout on either platform. For example, on Windows PowerShell:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe venice-ai-keyring.py
```

On macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python venice-ai-keyring.py
```

With the Linux suite installer, run `venice-ai-keyring` or open the application
from the desktop's applications menu. Run the manager in a normal interactive
login session so it can display the system's credential prompts. Unattended
services can use the explicit environment mode below.

## Store or import a key

1. Open **Venice AI API Keyring** and check **Storage provider** for your platform.
2. Enter your Venice API key in the masked **API key** field and select
   **Store or Replace Key**. To copy a key you already use from `VENICE_API_KEY`,
   `.env` or `venice.env`, select **Import Existing Key** instead.
3. Follow the provider-specific prompts described below. Choose a password
   or passphrase that is separate from your operating system login password.
4. Verify that **Credential source** names the native provider and **Keyring
   state** is **Locked**. Storing selects secure keyring mode and locks the
   credential.
5. Close and reopen the Venice applications. Remove obsolete plaintext key
   copies from your local files and shell configuration after verifying the
   secure store works. Importing the key leaves the original copy in place.

### Linux — GNOME Keyring

The system displays a prompt when creating the **Venice AI API Keys** collection.
Choose a non-empty password for the dedicated collection. You can also manage it
using **Passwords and Keys** (Seahorse).

![Venice API Keyring manager showing a locked GNOME collection](../images/keyring-manager.png)

*The manager showing a mocked Linux Secret Service state.*

### Windows — Credential Manager

Choose a separate passphrase of at least 12 characters in the Windows credential
dialog, then confirm it. This passphrase is used to encrypt the API key with a
salted password-derived key and authenticated encryption before saving it in
Windows Credential Manager. The passphrase itself is never saved. Unlocking
creates a separate session-only Windows credential containing the derived
unlock key. **Lock** removes this session credential so that the encrypted API
key requires the passphrase again. Windows discards session credentials at
sign-out. If you forget the passphrase, you will need to remove the encrypted
Venice entry and store a new API key using Windows Credential Manager.

![Venice API Keyring manager showing Windows Credential Manager and locked status](../images/keyring-manager-windows.png)

*The manager displaying mocked Windows provider information; the password prompt is supplied by Windows.*

### macOS — Keychain

The system requests a password for the dedicated **Venice AI API Keys** keychain.
The keychain is located at `~/Library/Keychains/Venice AI API Keys.keychain-db`.
Use a non-empty, separate password. The manager checks that the keychain cannot
be unlocked with an empty password, then requests authentication before storing
an item. macOS may also ask you to authorize the Python executable to read or
change the Keychain item. Use the dedicated keychain in **Keychain Access** when
managing its password or access controls.

![Venice API Keyring manager showing macOS Keychain and locked status](../images/keyring-manager-macos.png)

*The manager displaying mocked macOS provider information; the password and access-control prompts are supplied by macOS.*

Use **File → Theme** to choose Light or Dark, **View → Toggle Full Screen**
(`F11`) to change the window size, and **File → Quit** to close the manager.

## Use the keyring in the tools

Applications that have a masked API-key field display the platform's storage
provider followed by **(unlock when needed)**. Select **Refresh Models** or start
a Venice operation. If the store is locked, it asks for the password or
passphrase. Canceling the prompt leaves the request unauthorized, even if a
legacy API key is present in the environment.

![Image to Text showing its shared credential source in Linux keyring mode](../images/image-to-text-keyring.png)

The secure store can stay unlocked for multiple Venice requests and applications
in the login session. Local editing, importing and rendering of cached media can
continue while it is locked. The Video Project Builder's periodic balance and
estimate updates defer access while locked, and an explicit refresh can request
an unlock.

Choose **Lock** in the keyring manager when you finish. Subsequent Venice
operations must authenticate again to retrieve the key. A request already sent
to Venice can still complete. You can also choose **Unlock** in the manager
before opening the other tools. **Refresh Status** checks the lock state without
prompting. The secure provider may also be accessible to other processes in the
same login session while unlocked, so lock it when you want to require the
password again.

Select **Store or Replace Key** to update the stored credential. **Delete Stored
Key** authenticates the operation, removes the stored Venice entry and locks
access. Keyring mode stays selected after deletion.

The saved credential source is a non-secret setting containing only `keyring`
or `environment`. With the platform defaults, it is stored in:

| Platform | Preference location |
| --- | --- |
| Linux | `~/.config/venice-ai-tools/credential-source` |
| Windows | `%LOCALAPPDATA%\venice-ai-tools\credential-source` |
| macOS | `~/Library/Application Support/venice-ai-tools/credential-source` |

An absolute `XDG_CONFIG_HOME` overrides the preference directory. Earlier
preferences stored under `~/.config/venice-ai-tools` can be read on Windows and
macOS when the native preference is absent.

## Command-line management

Use `venice-ai-keyring` in an installed Linux suite. When running from a source
checkout with the shared Python environment activated, substitute
`python venice-ai-keyring.py` for `venice-ai-keyring` on any platform.

```bash
venice-ai-keyring store
venice-ai-keyring store --from-environment
venice-ai-keyring status
venice-ai-keyring unlock
venice-ai-keyring lock
venice-ai-keyring delete
```

`store` reads the API key from a masked terminal prompt. `store --from-environment`
imports the existing value. Both store commands use the native password prompt,
select keyring mode and lock the credential. None prints the stored API key.
`status` displays only the selected source and the keyring lock state.

## Explicit environment mode for automation

For deliberate non-interactive commands, set `VENICE_CREDENTIAL_SOURCE=environment`
for the desired process and supply its `VENICE_API_KEY` securely in the environment.
For example, from a Linux or macOS shell that already contains the key:

```bash
VENICE_CREDENTIAL_SOURCE=environment python list-models.py
```

From a Windows PowerShell session that already contains the key:

```powershell
$env:VENICE_CREDENTIAL_SOURCE = 'environment'
python list-models.py
Remove-Item Env:VENICE_CREDENTIAL_SOURCE
```

Environment mode also supports local `.env` and `venice.env` files for existing
workflows. These files contain plaintext credentials and should be kept private.
To select environment mode for later normal launches, use **Use Environment** in
the manager or run `venice-ai-keyring use-environment`. The stored keyring entry
can still be managed independently.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Secure storage unavailable | Verify the platform dependencies from `requirements.txt` and run in an interactive desktop session. On Linux, check that GNOME Keyring is running. |
| Unlock canceled or authentication failed | Retry the operation or use **Unlock** in the keyring manager with the separate Venice keyring password or passphrase. |
| No stored API key | Open the manager, enter the API key and select **Store or Replace Key**. |
| A legacy field is still showing | Reopen the application and check the selected source. An explicit `VENICE_CREDENTIAL_SOURCE=environment` overrides the saved preference. |
| Mac keychain has an empty password | Set a non-empty password for the dedicated Venice keychain in Keychain Access before storing the API key. |
| Windows passphrase forgotten | Delete the `VeniceAITools/ApiKey/Encrypted/v1` and `VeniceAITools/ApiKey/UnlockedSession/v1` entries in Windows Credential Manager, then set up a new API key. This removes the previous encrypted credential. |

Suno account authorization uses its separate [OAuth workflow](suno-oauth-setup.md).
