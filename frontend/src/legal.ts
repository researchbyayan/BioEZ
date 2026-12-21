export const LEGAL_VERSION = '2026-12-19';
export const LEGAL_DATE = 'December 19, 2026';

export interface LegalSection {
  heading: string;
  body: string;
}

export const PRIVACY_SECTIONS: LegalSection[] = [
  {
    heading: 'What we collect',
    body: 'When you create an account, we store your name, email, birth year, country, optional school, study level, the Terms/Privacy version you accepted, and whether you opted in to update emails (off by default). When you use BioEZ, we store your chats and compressed WebP versions of images you attach. If you save your own AI API key, we store it encrypted.',
  },
  {
    heading: 'What we do not collect',
    body: 'We do not store your password (Neon Auth handles sign-in). We do not collect browsing history or anything outside BioEZ. Local audio recorded for optional offline dictation stays on your computer and is deleted right after transcription.',
  },
  {
    heading: 'Where your data goes',
    body: 'Your account, profile, chats, compressed images, and encrypted keys are stored with Neon. If you sign in with Google, Google handles sign-in. If you sign in with Publik, Publik handles your Publik account and usage percentage. Your questions and up to 24 recent chat messages are sent to the AI provider you choose to generate answers.',
  },
  {
    heading: 'Security',
    body: 'BioEZ uses standard encryption. Saved API keys are encrypted with AES-256-GCM using a fresh random IV per key, and the encryption secret is stored only in server secrets, never in the database, source code, or application. Chats are encrypted in transit (HTTPS) and at rest, not end-to-end encrypted.',
  },
  {
    heading: 'How long we keep it & deletion',
    body: 'We keep your data until you request deletion. You can download your local profile directly inside Account → Your data. To request a copy of your cloud chat history or request deletion of your account and data, use Request data or Request deletion of data (emails labez@duck.com). Approved deletions are removed from active tables immediately and from backups within 30 days.',
  },
  {
    heading: 'Ages 13+ and your rights',
    body: 'BioEZ is for users aged 13 and older. We block under-13 sign-ups and store nothing for them. You can view, download, edit, and delete your data at any time.',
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
