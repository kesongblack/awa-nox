# Connecting Nox to Google (Drive, Docs, Sheets, Calendar)

This takes about 15 minutes, once. You make a small "OAuth client" in your own Google Cloud project, paste its ID and secret into Nox, then approve access on Google's own page. Nothing is created for you, and nothing is shared with anyone else. Gmail is included read-only (search and read; save a copy as a local-only document).

What Nox asks for, in two steps:

| Step | What Google is asked | What it allows |
|---|---|---|
| 1. Connect (read only) | `drive.readonly`, `calendar.readonly`, `gmail.readonly` | Read your Drive files, Docs, Sheets, calendar and Gmail. Nothing can be changed. Nox has no code to send, draft, delete or label mail. |
| 2. Allow edits (optional, later) | `documents`, `spreadsheets`, `calendar.events`, `drive.file` | Apply a change you accepted in Nox; add calendar events; create NEW Docs for uploads. Every change is a proposal you accept first. |

## A. In Google Cloud Console (on the laptop or any computer)

1. Open <https://console.cloud.google.com> and sign in with the Google account whose files and calendar Nox should use.
2. At the top, click the project picker, then **New project**. Name it `Nox`, click **Create**, and make sure it is selected.
3. Go to **APIs & Services > Library**. Search for and **Enable** each of these four:
   - Google Drive API
   - Google Docs API
   - Google Sheets API
   - Google Calendar API
   - Gmail API
4. Go to **APIs & Services > OAuth consent screen** (also called **Google Auth Platform**). Click **Get started** and fill in:
   - App name: `Nox`
   - User support email: your email
   - Audience: **External** (choose **Internal** only if this is a Google Workspace company account; Internal needs no test users and its sign-ins don't expire)
   - Contact email: your email
   - Accept the policy and click **Create**.
5. Open **Audience**. Leave **Publishing status: Testing**. Under **Test users**, click **Add users** and add your own Google account address. Save.
6. Open **Data access** (Scopes) > **Add or remove scopes**. Add these (paste into the "manually add scopes" box if they don't show up):
   - `https://www.googleapis.com/auth/drive.readonly`
   - `https://www.googleapis.com/auth/calendar.readonly`
   - `https://www.googleapis.com/auth/gmail.readonly`
   - for step 2 later: `https://www.googleapis.com/auth/documents`, `https://www.googleapis.com/auth/spreadsheets`, `https://www.googleapis.com/auth/calendar.events`, `https://www.googleapis.com/auth/drive.file`
   
   Save.
7. Open **Clients** (or **Credentials > Create credentials > OAuth client ID**). Click **Create client**:
   - Application type: **Web application**
   - Name: `Nox`
   - **Authorized redirect URIs**, add both:
     - `https://rocalworks-ubuntu.tail9602d6.ts.net/api/google/callback`
     - `http://localhost:8780/api/google/callback`
   - Click **Create**.
8. Google shows a **Client ID** (ends in `.apps.googleusercontent.com`) and a **Client secret**. Copy both (the secret can be shown again later under the client's details).

## B. In Nox

9. Open Nox from the address you normally use (`https://rocalworks-ubuntu.tail9602d6.ts.net/`) and go to **Settings > Google (Drive, Docs, Sheets, Calendar)**. Nox shows the exact redirect address to register; it must match step 7.
10. Paste the **Client ID** and **Client secret** and tap **Save client**. They are stored in a private file on the laptop (`~/AWA-data/google.json`, readable only by you), never shown again and never logged.
11. Tap **Connect Google (read only)**. This is the consent click:
    - Choose your account.
    - Google will say **"Google hasn't verified this app"** (normal for a personal app in Testing mode). Click **Continue** (or **Advanced > Go to Nox (unsafe)**).
    - Tick the permissions listed (Drive, Calendar and Gmail, all read-only) and click **Continue**.
    - You land on a "Connected" page. Go back to Nox: Settings now shows your account and the access granted.
12. Try it: in Chat tap **+ > Google Drive and Calendar…**, search a file, tap **Read it here**, open the **Calendar** tab, or the **Mail** tab.

## C. Edits (optional, only when you want them)

13. Settings > Google > **Allow edits…** repeats the consent click, now with the four extra permissions. Afterwards you can switch edits **off/on** from Settings at any time (instant, no Google visit).
14. Then, in the Google dialog: open a Doc or Sheet, describe the change, tap **Suggest a change**, check the before/after, tap **Accept and save to Google**. The previous version is saved on the laptop (`~/AWA-data/google-versions/`) and Google keeps its own version history. If the file changed in Google after the proposal, nothing is written. Calendar changes are made the same way and never send invitations or notify guests.

## Several Google accounts (for example Work and Personal)

15. Use the same Cloud project and the same client. In the Cloud Console, **Audience > Test users**, add every extra address (up to 100).
16. In Nox, Settings > Google, type a name such as `Work` and tap **Add another account**. Do the consent click signed in as that account. Each account has its own read/edit permissions, its own **Edits on/off** switch, its own rename and **Disconnect**.
17. In the Google dialog a picker appears at the top when more than one account is connected. A proposed change is always applied to the account it was made for, and every cloud-log entry names the account.
18. Signing in as the wrong Google account while reconnecting an existing entry is refused and changes nothing. A Workspace company account may refuse the consent if its admin blocks third-party apps; the admin must then allow the client.

## Good to know

- **Testing mode sign-ins expire after 7 days** for External apps. When Nox says Google no longer accepts the connection, just tap **Connect Google** again (about 10 seconds). To avoid it, either use an Internal Workspace client, or set the consent screen's Publishing status to **In production** (it stays private to you; Google just keeps showing the "unverified" warning, and you can still click through it).
- If Google refuses the `.ts.net` redirect address in step 7, register only the `localhost` one and do the connect step from the laptop at `http://localhost:8780/`.
- **Disconnect** (Settings > Google) deletes the saved sign-in and revokes it at Google. You can also remove access at <https://myaccount.google.com/permissions>.
- **Privacy rules that still apply:** local-only topics and documents are never uploaded to Google; a document or topic must be marked cloud-allowed, and you see the exact text before upload. Google files you read are handled by the local model, not sent to Claude. Every write, upload, connect/disconnect and edits on/off is in **Settings > Cloud log**.
