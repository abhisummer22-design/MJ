# Connecting Gmail to MJ

MJ can read, search, summarize and draft your mail, and send it after you confirm. Before
any of that works you have to give MJ an OAuth client of your own. This is a one-time
setup, and it is the one step nothing in MJ can do for you: Google issues OAuth clients
per project, to the person who owns the project.

Note what this is *not*. You never give MJ your Google password. The client ID and secret
below identify the application to Google; the actual authorization happens on Google's own
sign-in page, and what MJ ends up storing is a token you can revoke at any time.

## 1. Create the OAuth client

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a project,
   or select one you already have.
2. Enable the **Gmail API** for that project (APIs & Services → Library → Gmail API →
   Enable).
3. Configure the OAuth consent screen if you have not already:
   - User type **External** is fine for a personal account.
   - Add your own Gmail address under **Test users**. While the app is in testing mode,
     Google refuses sign-in from any account that is not listed there — this is the single
     most common reason a first connection attempt fails.
4. Go to **Credentials → Create credentials → OAuth client ID**, and choose application
   type **Desktop app**.
5. Copy the **client ID** and **client secret** it shows you.

You do not need to configure a redirect URI. Desktop-app clients are allowed to redirect to
any loopback port, which is what MJ uses so it does not collide with whatever else is
running on your machine.

## 2. Give them to MJ

Open MJ → Settings (⚙) → **Gmail**, paste the client ID and secret, and press **Save**.
They are stored in your local `.env` file alongside MJ's other keys, and MJ only ever
reports back a masked preview of them.

## 3. Connect your account

Press **Connect Gmail**. Your browser opens Google's sign-in page; pick the account you
want MJ to use and approve the access. The tab tells you when it is done, and MJ's settings
update to show which account is connected.

The scopes MJ asks for are deliberately narrow:

| Scope | Why |
| --- | --- |
| `gmail.readonly` | Reading the inbox, searching, and summarizing |
| `gmail.compose` | Creating drafts, and sending the ones you approve |

Notably absent is `gmail.modify`, which would also let MJ delete your mail. MJ has no
feature that needs it, so it does not ask for it.

## What MJ can do once connected

| Ask for | Tool | Confirmation |
| --- | --- | --- |
| "check my email", "unread mails" | `gmail.inbox` | No |
| "emails from anita@work.com", "find the mail about the invoice" | `gmail.search` | No |
| "summarize my emails" | `gmail.summarize` | No |
| "draft a reply to that" | `gmail.draft` | No — a draft is not sent |
| "send it" | `gmail.send` | **Yes, always** |

Sending is the only one that requires confirmation, because it is the only one that leaves
your machine and cannot be taken back. MJ's normal path is to draft first and show you the
message, so what gets sent is the text you actually approved rather than a regenerated
version of it.

## Where the authorization is stored

In `data/.gmail_token.json`, written with owner-only permissions and never logged or
returned over the API. Being straight about the limits of that: file permissions are a real
boundary on Linux and macOS, but on Windows `chmod` only toggles the read-only flag, so
what protects it there is your Windows user account — any program running as you can read
it, much as it could read your browser's saved cookies. Storing it in the OS keychain
(DPAPI on Windows) would be stronger and is a reasonable future change.

## Disconnecting

Settings → Gmail → **Disconnect** deletes MJ's stored token from this machine, and MJ stops
being able to reach your mail immediately.

That does not revoke the grant on Google's side. To do that, go to your Google Account →
Security → **Your connections to third-party apps & services**, and remove the app there.

## When it does not work

| What you see | What it usually means |
| --- | --- |
| "Gmail is not set up yet" | No client ID/secret saved — step 2 above |
| "No Gmail account is connected" | Credentials saved, but step 3 has not been done |
| Google says the app is blocked or unverified | Your address is not in the project's **Test users** list |
| `invalid_client` during connect | The client ID or secret is wrong, or from a different project |
| "Gmail authorization failed… Reconnect" | The stored token was revoked or expired; press Connect again |
