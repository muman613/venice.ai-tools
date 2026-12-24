# Venice AI API Keyring

Use a dedicated GNOME Keyring collection to share one Venice API key across the
desktop and command-line tools. SecretStorage communicates with the Linux
Secret Service running in your desktop session. The key and the keyring
password are managed by that service.

## Set up GNOME Keyring

Install the [suite](../README.md#installation) to include the Python SecretStorage
dependency. On Ubuntu or Debian, install GNOME Keyring and its Passwords and Keys
manager if they are missing.

```bash
sudo apt install gnome-keyring seahorse
```

Run the tools in your normal graphical login session so the Secret Service can
display its password prompts. An SSH session or unattended service may need the
explicit environment credential mode described below.

1. Open **Venice AI API Keyring** from the applications menu, or run
   `venice-ai-keyring`. From source, activate the shared virtual environment and
   run `python venice-ai-keyring.py`.
2. Enter your Venice API key in the masked **API key** field and select
   **Store or Replace Key**. To copy a key you already use from `VENICE_API_KEY`,
   `.env` or `venice.env`, select **Import Existing Key** instead.
3. When the system asks to create the **Venice AI API Keys** keyring, choose a
   non-empty keyring password. Keep this collection dedicated to Venice so the
   desktop's login keyring can continue to serve its other applications.
4. After saving, verify that **Credential source** is **GNOME Keyring** and
   **Keyring state** is **Locked**. The applications remember the selected
   credential source in `~/.config/venice-ai-tools/credential-source` (or under
   a configured `$XDG_CONFIG_HOME`). This preference contains only the source name.
5. Close and reopen the Venice applications. Remove any obsolete plaintext key
   copies from your local files and shell configuration after verifying the new
   keyring works. Importing a key leaves the original copy available for migration.

![Venice API Keyring manager indicating that the dedicated keyring is locked](../images/keyring-manager.png)

*The manager showing a locked collection with a mocked Secret Service state.*

Use **File → Theme** to choose Light or Dark, **View → Toggle Full Screen**
(`F11`) to change the window size, and **File → Quit** to close the manager.

## Use the keyring in the tools

Applications that have a masked API-key field show **GNOME Keyring (unlock when
needed)** in its place. Select **Refresh Models** or start a Venice operation.
If the collection is locked, the system displays its unlock prompt. Enter the
keyring password to make the API key available. Canceling leaves the request
unauthorized, even if a legacy API key is present in the environment.

![Image to Text showing the shared GNOME Keyring credential source](../images/image-to-text-keyring.png)

The keyring can remain unlocked during a session, so you can use several tools
without repeatedly entering its password. Each Venice request uses the API key
for authentication. Local editing, importing, and rendering of cached media can
continue while the collection is locked. The Video Project Builder's periodic
balance and estimate updates defer credential access while locked, and an
explicit refresh can request an unlock.

Choose **Lock** in the keyring manager when you are finished. Subsequent Venice
operations must retrieve the key again and prompt for unlock as needed. A
request already sent to Venice can still complete. You can also choose **Unlock**
in the manager before opening a tool. **Refresh Status** checks the collection
without unlocking it. You can manage the collection from **Passwords and Keys**
(Seahorse) as well. Other processes in your login session may be able to access an
unlocked collection, so lock it when you want to require the password again.

Select **Store or Replace Key** to update the stored credential. **Delete Stored
Key** removes the Venice entry and locks the collection. It preserves keyring
mode, so an old environment key will not be used automatically.

## Command-line management

All these commands work from an installed suite. When running from a source
checkout, substitute `python venice-ai-keyring.py` for `venice-ai-keyring`.

```bash
venice-ai-keyring store
venice-ai-keyring store --from-environment
venice-ai-keyring status
venice-ai-keyring unlock
venice-ai-keyring lock
venice-ai-keyring delete
```

`store` reads the API key from a masked terminal prompt. `store --from-environment`
imports the existing value and both store commands select
keyring mode and lock the collection. None of these commands prints the stored
API key. `status` displays only the selected source and the keyring lock state.

## Explicit environment mode for automation

To run a particular non-interactive command with the existing environment
credential mechanism, set `VENICE_CREDENTIAL_SOURCE=environment` for that
process and supply its `VENICE_API_KEY` securely in the environment. For example,
in a shell that already contains the key:

```bash
VENICE_CREDENTIAL_SOURCE=environment list-models
```

The same mode supports local `.env` and `venice.env` files for existing workflows.
These files contain plaintext credentials and should be kept private. To select
environment mode for future normal launches, use **Use Environment** in the
manager or run `venice-ai-keyring use-environment`. The stored keyring entry can
still be managed independently.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Keyring unavailable | Verify SecretStorage is installed and GNOME Keyring is running in your desktop login session. |
| Unlock canceled or timed out | Unlock the collection in **Venice AI API Keyring** or retry the requested operation. |
| No stored API key | Open the manager, enter your key and select **Store or Replace Key**. |
| A legacy field is still showing | Reopen the application and check its selected source. An explicit `VENICE_CREDENTIAL_SOURCE=environment` overrides the saved preference. |
| No password prompt when unlocking | Verify in Passwords and Keys that the dedicated collection is protected by a non-empty password. The default login keyring may open automatically at login. |

Suno account authorization uses its separate [OAuth workflow](suno-oauth-setup.md).
