export const LEGAL_VERSION = '2026-12-22';
export const LEGAL_DATE = 'December 22, 2026';

export interface LegalSection {
  heading: string;
  body: string;
}

export const PRIVACY_SECTIONS: LegalSection[] = [
  {
    heading: 'What we collect',
    body: 'If you sign in with Google or email, our sign-in service stores your name, email address and sign-in details. Your BioEZ profile (name, birth year, country, optional school, study level, the Terms/Privacy version you accepted, and whether you opted in to update emails, off by default) is saved on your computer. So are your chats, attached images, flashcards, quizzes, Guide me sessions, progress and any AI API key you save.',
  },
  {
    heading: 'What we do not collect',
    body: 'BioEZ itself does not store your password; the sign-in service (Neon Auth) handles it. We do not receive your chats, study data or API keys. We do not collect browsing history. Local audio recorded for optional offline dictation stays on your computer and is deleted right after transcription.',
  },
  {
    heading: 'One account for BioEZ and ChemEZ',
    body: 'BioEZ and ChemEZ are both part of LabEZ and share one sign-in service, so the same Google or email account works in both. Your BioEZ chats, study data and API keys are not shared with ChemEZ.',
  },
  {
    heading: 'Where your data goes',
    body: 'Google and email accounts are stored with Neon. If you sign in with Google, Google handles sign-in. If you sign in with Publik, Publik handles your Publik account and usage percentage. To generate answers, your question, attached images and up to 24 recent chat messages are sent to the AI provider you use. Making or grading flashcards, quizzes and Guide me lessons also sends the topic, your answers or parts of the chat you picked. To look up facts and structures, BioEZ sends names, identifiers or search terms to public science databases: PubChem, UniProt, the Protein Data Bank, NCBI and Crossref. BioEZ also contacts GitHub to check for updates. Each service handles what it receives under its own policy.',
  },
  {
    heading: 'Security',
    body: 'Data sent over the internet uses HTTPS. Saved API keys are kept in a file that only your computer user account can read; the file is not encrypted. Chats and study data are saved unencrypted in the BioEZ data folder. Each BioEZ account has its own chats, study data and profile, and BioEZ shows them only while that account is signed in. This is not a lock: someone using the same computer user account could still open the files. Saved API keys and the chosen AI service are shared by every BioEZ account on that computer user account. On a shared computer, use separate computer user accounts.',
  },
  {
    heading: 'How long we keep it & deletion',
    body: 'Data on your computer stays there until you delete it, and signing out does not delete it. You can delete chats, flashcards, quizzes and progress inside BioEZ (Guide me sessions cannot be deleted one by one yet), and download your profile and study data in Account → Your data. We cannot see, copy or delete what is on your computer. To get a copy of your sign-in account data, or to delete that account, email labez@duck.com or use the request buttons in Account. Deleting it also ends your access to ChemEZ with that account. We remove approved deletions from the sign-in service, and from backups within 30 days.',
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
    body: 'AI-generated explanations, diagrams, pathways, and protein or molecular structures may contain errors. BioEZ checks some structures and diagram labels locally, but cannot guarantee scientific, medical, or exam accuracy. BioEZ is not medical advice. Always verify work before submitting graded assignments.',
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
