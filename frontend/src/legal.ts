export const LEGAL_VERSION = '2026-12-23';
export const LEGAL_DATE = 'December 23, 2026';

export interface LegalSection {
  heading: string;
  body: string;
}

export const PRIVACY_SECTIONS: LegalSection[] = [
  {
    heading: 'What we collect',
    body: 'If you sign in with Google or email, our sign-in service stores your name, email address and sign-in details. Your BioEZ profile (name, birth year, country, optional school, study level, the Terms/Privacy version you accepted, and whether you opted in to update emails, off by default) is saved on your computer. So are your chats, attached images, flashcards, quizzes, Guide me sessions, progress, chosen AI service and any AI API key you save. While you are signed in, BioEZ also keeps a backup of all of these online, so they follow your account to another computer. The backup starts only after you accept this version of the policy.',
  },
  {
    heading: 'What we do not collect',
    body: 'BioEZ itself does not store your password; the sign-in service (Neon Auth) handles it. Publik keys are not included in the backup. We do not sell your data or use your chats to train AI. We do not collect browsing history. Local audio recorded for optional offline dictation stays on your computer and is deleted right after transcription.',
  },
  {
    heading: 'One account for BioEZ and ChemEZ',
    body: 'BioEZ and ChemEZ are both part of LabEZ and share one sign-in service, so the same Google or email account works in both. Your BioEZ profile, chats, study data and API keys are stored separately and are not shared with ChemEZ.',
  },
  {
    heading: 'Where your data goes',
    body: 'Sign-in accounts and the online backup are stored with Neon, on servers in the United States. If you sign in with Google, Google handles sign-in. If you sign in with Publik, Publik handles your Publik account and usage percentage. To generate answers, your question, attached images and up to 24 recent chat messages are sent to the AI provider you use. Making or grading flashcards, quizzes and Guide me lessons also sends the topic, your answers or parts of the chat you picked. To look up facts and structures, BioEZ sends names, identifiers or search terms to public science databases: UniProt, the Protein Data Bank, NCBI and Crossref. BioEZ also contacts GitHub to check for updates. Each service handles what it receives under its own policy.',
  },
  {
    heading: 'Security',
    body: 'Data sent over the internet uses HTTPS. In the online backup, API keys are encrypted before they are stored, and BioEZ gives each account access only to its own data. Chats and study data in the backup are not end-to-end encrypted: the BioEZ owner runs the service and could technically read them, and could technically decrypt saved keys. On your computer, saved API keys are kept in a file that only your computer user account can read; the file is not encrypted. Chats and study data are saved unencrypted in the BioEZ data folder. Each BioEZ account has its own chats, study data, profile, AI service and API keys, and BioEZ shows them only while that account is signed in. This is not a lock: someone using the same computer user account could still open the files. On a shared computer, use separate computer user accounts.',
  },
  {
    heading: 'How long we keep it & deletion',
    body: 'Data on your computer and in the online backup stays until you delete it, and signing out does not delete it. When you delete a chat, flashcard, quiz or saved key inside BioEZ, it is also removed from the backup and from your other computers the next time they connect (Guide me sessions cannot be deleted one by one yet). You can download your profile and study data in Account → Your data. We cannot see, copy or delete what is only on your computer. To get a copy of your account and backup, or to delete them, email labez@duck.com or use the request buttons in Account. Deleting the sign-in account also ends your access to ChemEZ with that account. We remove approved deletions from the sign-in service and the online backup, and from Neon’s recovery copies within 30 days.',
  },
  {
    heading: 'Ages 13+ and your rights',
    body: 'BioEZ is for users aged 13 and older. If the birth year you enter shows you are under 13, BioEZ does not save a profile. Because sign-in comes before that question, a sign-in account may already exist; email labez@duck.com and we will delete it.',
  },
  {
    heading: 'Updates to this policy',
    body: 'When we update the Terms or Privacy Policy, we increase the version number and show a "We updated" screen at your next launch so you can review and accept the new version (or log out).',
  },
];

export const TERMS_SECTIONS: LegalSection[] = [
  {
    heading: 'Free to use, provided as is',
    body: 'BioEZ is provided free of charge and "as is" without warranties of any kind. Features may change over time.',
  },
  {
    heading: 'Study tool: verify answers',
    body: 'AI-generated explanations, diagrams, pathways, and protein structures may contain errors. BioEZ checks diagram labels and sequence calculations locally, but cannot guarantee scientific, medical, or exam accuracy. BioEZ is not medical advice. Always verify work before submitting graded assignments.',
  },
  {
    heading: 'Your API key and costs',
    body: 'If you connect your own API key (such as OpenAI, Anthropic, or Gemini), you are responsible for keeping it safe and for any charges billed by your provider. Publik users must also follow Publik’s own terms.',
  },
  {
    heading: 'Fair use',
    body: 'Do not abuse, attack, or scrape BioEZ or its services. We may suspend accounts that misuse the service.',
  },
  {
    heading: 'Template notice',
    body: 'These Terms and Privacy Policy are plain-language templates for review by the owner and are not legal advice.',
  },
];

/** Shown first in the Privacy Policy when BioEZ is used in a browser. */
export const WEB_PRIVACY: LegalSection = {
  heading: 'Using BioEZ in a browser',
  body: 'In a browser, BioEZ runs on a server hosted by Render in the United States instead of on your computer. Where this policy says something is saved or calculated on your computer, it happens on that server. Your questions, images, chats, study data and AI keys pass through it, and it keeps a temporary working copy while you use BioEZ. That copy is removed after you sign out or stop using BioEZ for a while; the lasting copy is the online backup described below. A cookie keeps you signed in for up to 90 days. 3D models are downloaded from Hugging Face. If you sign in with Publik, your Publik key is kept encrypted in a cookie that only our server can read. Dictation is available only in the desktop app. You can ask a few questions before signing in. Those questions and images are answered by free AI models hosted by services such as NVIDIA and OpenRouter, which may keep them under their own terms, so do not include personal information. We count them using a cookie and, for the current day, your network address. Chats made without signing in are not backed up. A bug report goes to Publik only when you press Send Report, with the details shown on that page.',
};
