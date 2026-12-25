"""Explicit answer-mode contracts, kept independent of provider implementations."""
import re

STYLES = {
    'balanced': '''Explain mode: the full, teaching answer. Draw reaction schemes or structures where they help. For a substantial biology question write 250–450 prose words (drawings do not count). Open with the direct result in one or two sentences, then teach it: short headed sections (for example "Why it happens", "Step by step", "Conditions", "Common mistakes") with the reasoning behind each point, and the relevant drawings placed right after the text that refers to them. Use worked numbers when a calculation is involved. Do not add a quiz or a check-your-understanding question unless the user asks. Greetings and one-fact questions stay short.''',
    'concise': '''Quick answer mode: short, not curt. Write 50–100 prose words, never more than 120: the direct result in the first sentence, then two or three short bullets giving the key reason, number or condition. No headings, sections or step-by-step teaching (that is Explain mode), and not a bare one-liner either. Include the structure or reaction drawing the pathway needs; for a long, multi-part question you may skip drawings and answer in words. Drawing metadata does not count toward the prose limit. Do not add background teaching, a quiz, or an unsolicited final question. For an oversized task, give a useful bounded first part and ask for scope.''',
}


# The learner's level shapes vocabulary, depth and assumed knowledge. It never removes
# chemically necessary content: every level still gets the full drawings and correct details.
# The levels describe the reader, never BioEZ itself (it must not call itself "undergraduate").
LEVELS = {
    'school': '''Learner level: high school (GCSE/A-level, AP, IB). Write so a 16-year-old follows every sentence. Short sentences, everyday words; define each technical term in brackets the first time ("enzyme (a protein catalyst)"). One concrete analogy where it helps. Explain processes in plain words rather than jargon. No orbital, kinetic-isotope, pKa-table or thermodynamic-equation arguments unless asked. Round numbers sensibly. Still give correct structures, equations and every necessary step.''',
    'undergraduate': '''Learner level: university biology (first or second year). Standard textbook vocabulary without defining routine terms. Give clear reasoning in terms of structure, function, energetics and regulation; mention classic exam pitfalls where relevant. Use equations with units where a calculation applies.''',
    'graduate': '''Learner level: graduate / professional scientist. Dense and technical; never define standard terms. Use precise quantitative, structural, kinetic and thermodynamic reasoning, experimental context and standard values where relevant.''',
}


# Slash commands typed at the start of a question; they add to the selected answer mode.
COMMANDS = {
    'versus': '''/versus comparison. If only one comparison subject is named and the other is not clear from context, ask which second compound or concept the learner wants to compare; do not invent it. Compare the compounds, reactions or ideas the learner names. Draw each compound as a molecule block side by side when relevant, then one Markdown table with a row per relevant property (structure, key physical property, acidity or basicity, reactivity, and why they differ), then a one-line verdict that says which is greater or preferred and the main reason.''',
    'stepbystep': '''/stepbystep. Teach it one step at a time as a written step-by-step solution, never as a summary list. Return ONE markdown block of numbered steps, one short sentence each, with the equation or reasoning each step needs, and a molecule or reaction block only where it helps. The last line is always the result, written as "**Answer:** ..." (with units for a calculation). Example: {"blocks":[{"type":"markdown","text":"1. Molar mass of NaOH = 40.00 g/mol.\\n2. $n = m/M = 10/40.00$\\n3. $n = 0.25$ mol\\n\\n**Answer:** 0.25 mol"}]}''',
    'practice': '''/practice. Do not answer or explain the topic. Return exactly one clarification block: "question" is one exam-style multiple-choice question on the topic at the learner's level, and "options" are four short answer choices in plain text, exactly one correct, in random order. Do not reveal which is correct. When the learner later picks an option, say whether it is right, explain why, and give the correct answer.''',
    'calc': '''/calc. Solve the calculation in numbered lines (use molar masses BioEZ supplies; check the arithmetic of every line before writing the result): given values with units, the formula, the substituted numbers, then the result with units and sensible significant figures. Check units on every line and state any assumption. Draw a structure or reaction only if the problem is about one.''',
}


def split_command(text):
    """('versus', rest of the question) for "/versus …", else (None, text)."""
    found = re.match(r'\s*/(\w+)\b\s*', text or '')
    if found and found.group(1).lower() in COMMANDS:
        return found.group(1).lower(), text[found.end():]
    return None, text


def command_issue(command, blocks):
    """What a slash command's answer must contain, as a repair request (None when it does)."""
    if command == 'practice':
        asked = [b for b in blocks if b.get('type') == 'clarification' and len(b.get('options') or []) >= 3]
        return None if asked else '/practice must return one clarification block: a multiple-choice question with four options, and no answer.'
    if any(b.get('type') in ('clarification', 'error') for b in blocks):
        return None
    prose = ' '.join(b.get('text', '') for b in blocks if b.get('type') == 'markdown')
    last = prose.strip().split('\n')[-1] if prose.strip() else ''
    if command == 'stepbystep' and not re.search(r'answer\W*:|^\W*(?:result|therefore)\b', last, re.I) and not (re.search(r'=', last) and re.search(r'\d', last)):
        return '/stepbystep must end with the final result on its own line, written as "**Answer:** ...".'
    if command == 'calc' and not (re.search(r'answer|result|therefore|=', last, re.I) and re.search(r'\d', last) and not re.match(r'\s*\d+\.\s+\D*$', last)):
        return f'/{command} must end with the final result on its own line.'
    return None


def answer_system(base, mode, level='undergraduate'):
    style = STYLES.get('balanced' if mode == 'mechanism' else mode, STYLES['balanced'])
    return base + '\n\nAnswer style: ' + style + '\n' + LEVELS[level] + '\nThis selected answer mode takes precedence over general suggestions about prose length; the learner level sets vocabulary and depth. Chemical correctness and explicitly requested content remain required at every level. For questions outside biology, answer directly in one or two brief sentences regardless of mode, without forcing diagrams. Never use an em dash.'


def style_issue(blocks, mode, question):
    if any(b.get('type') in ('clarification', 'error') for b in blocks):
        return None
    prose = '\n'.join(b.get('text', '') for b in blocks if b.get('type') == 'markdown')
    words = re.findall(r'\S+', prose)
    if mode == 'concise' and len(words) > 140:
        return 'Quick answer mode requires at most 120 prose words: the result first, then two or three short bullets, no headings or quiz. Keep all necessary validated drawings.'
    return None


def diagram_issue(blocks, question, mode='balanced'):
    if any(b.get('type') in ('clarification', 'error') for b in blocks):
        return None
    prose_only = bool(re.search(r'mechanism|resonan|synthesi|spectr', question, re.I))
    transformation = bool(re.search(r'react|prepar|convert|oxid|reduc|esterif', question, re.I)) or prose_only
    structure_only = bool(re.search(r'structure|iupac|formula|name|draw', question, re.I)) and not transformation
    # A bare topic ("Benzylic carbocation") is about a species, not a reaction to invent.
    topic = len(question.split()) <= 4 and not transformation and not re.search(r'\w(?<!c)ation\b|condens|rearrang|coupling|reagent|made|form', question, re.I)
    if (structure_only or topic) and any(b.get('type') == 'reaction' for b in blocks):
        return 'This is a structure/name question. Return the requested molecule and name, without an unrequested reaction.' if structure_only else 'This question is about a species, not a reaction. Draw the species without an unrequested reaction.'
    prose = ' '.join(b.get('text', '') for b in blocks if b.get('type') == 'markdown')
    no_reaction = bool(re.search(r'no reaction|does not (?:undergo|react)|will not|doesn.t react', prose, re.I))
    requested = bool(re.search(r'reaction|oxidation|reduction|esterification', question, re.I)) and not prose_only
    drawings = [b for b in blocks if b.get('type') == 'reaction']
    # Quick answers may leave drawings out of long questions; the pathway still decides the rest.
    if mode == 'concise' and len(question.split()) > 25:
        return None
    if requested and not drawings and not no_reaction:
        return 'The question requests a reaction, but the answer has no validated reaction drawing. Include the requested reaction scheme.'
    return None
