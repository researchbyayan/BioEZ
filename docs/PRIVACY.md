# BioEZ data handling

BioEZ stores conversation text, attached images, generated diagrams, cached image
observations and model configuration in a local SQLite database in its application
data directory. Draft text and interface preferences also use local browser storage.
These files are not an encrypted database. Protect access to your operating-system
account and any backups you create.

API keys are saved in `credentials.json` in BioEZ’s data folder, readable only by your user account (permissions 0600), never in the chat database or chats. The operating-system keychain is not used.
Session-only mode keeps keys in memory; keys must be re-entered after closing or
restarting that service. Keys are not included in SQLite conversation backups.

Google and email accounts are handled by a sign-in service (Neon Auth) shared with
ChemEZ. Chats, study data, profiles, folders, the chosen AI service and API keys are
kept on this computer, separately for each BioEZ account.

While someone is signed in and has accepted the policy of December 23, 2026 or later,
BioEZ also backs up their chats, attached images, study data, profile, chosen AI service
and API keys to a service run by BioEZ's owner on Neon (United States). Folders and
Publik keys are not backed up. Traffic uses HTTPS. API keys are encrypted (AES-256-GCM)
before they are stored. Chats and study data are not end-to-end encrypted, so the owner
could technically read them, and the owner also holds the secret that decrypts saved
keys. BioEZ's backup is separate from ChemEZ's. Deleting an item in BioEZ deletes it
from the backup and, when they next connect, from the account's other computers. Set
`BIOEZ_CLOUD_HISTORY_URL` to an empty value to keep everything on this computer.

Your selected provider receives the question and relevant conversation context.
Without a separate image reader, a capable chat model also receives attached
images. With a separate reader, images go to that service and its text observations
go to the chat service. Both services' account terms and data retention apply.
Model discovery and connection checks also contact the configured service; the
image-reader connection check sends a generated blank image.

In a browser, BioEZ runs on a server hosted by Render (United States) instead of on your
computer. Questions, images, chats, study data and API keys pass through that server. It
keeps a temporary working copy for each signed-in browser and deletes it after sign-out or
about 20 minutes without use; API keys are held only in memory there. The lasting copy is
the online backup described above. A cookie that page scripts cannot read keeps the
browser signed in for up to 90 days. 3D models are downloaded from Hugging Face, and the
server refuses AI service addresses on private networks.

The installed app asks GitHub for the latest BioEZ release at launch and every few
hours. That request sends no conversation data; downloading an update happens only
when you click **Update**.

When you sign in with Publik, BioEZ tells Publik that the app was opened or is in use,
with a random install ID, app version and operating system. Set `DO_NOT_TRACK=1` to
turn this off. No questions, answers or chats are included.

BioEZ does not include other analytics, remote fonts or remote error reporting. Optional evaluation capture is a developer-only explicit
environment setting; it writes test prompts and outputs to a local folder. It must
stay disabled when handling private user conversations.

Deleting a chat removes its local messages, searchable records and derived library
entries. It does not erase data already sent to a provider, exported files,
independent backups or copies held by another application. Removing a key and
removing a conversation are separate actions. Deleting a conversation does not
require deleting the key used by other conversations.
