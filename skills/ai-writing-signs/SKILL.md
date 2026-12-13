---
name: ai-writing-signs
description: |
  Extra signs of AI writing that the humanizer skill does not cover. Use together with
  humanizer when writing or editing English prose: listed media coverage, claims
  attributed to databases or profiles, "X refers to" openings, 2026 hedging forms,
  source-availability hedges, unfilled placeholders, leaked markup or tracking tags,
  mid-2026 vocabulary, uniform sentence length, elegant variation. Also gives a short
  guide to plain human phrasing for rewrites.
license: MIT
metadata:
  version: "1.0.0"
---

# AI writing signs (additions to humanizer)

Load this skill together with `humanizer`. Humanizer has 26 patterns, numbered 1 to 26. This skill adds patterns W1 to W12 and a few small additions. It does not repeat humanizer. Apply humanizer's rules for protecting quotes, facts, numbers and the writer's voice to every edit here.

## Cautions

- A single sign is weak evidence. Several signs in one text are strong evidence.
- Humans write this way too. The models learned it from human text.
- Word lists change with the model and the year. A list that fits 2024 text can miss 2026 text.
- Fixing the signs is not the goal. If the real problem is missing content, weak sources or a wrong claim, fix that first. Smoothing the style can hide it.
- These are not signs: correct grammar, plain or bland prose, academic style, a mixed register, and transition words alone (such as "however" or "therefore").

## Patterns

### W1. Claims credited to databases, listings and profiles

Look for facts credited to a record, a directory or a profile page instead of stated directly. Forms: "records list him as", "was identified by the registry as", "her profile lists", "according to the database entry".

Why it reads as AI: the writer points at a source to look safe, and does not say the fact. State the fact. Name the source only if the reader needs to check it.

**Before**
> Public records list the company as having 40 employees, and its profile identifies it as a logistics provider.

**After**
> The company is a logistics provider with 40 employees.

### W2. "Maintains an active presence"

Look for "maintains an active social media presence", "has a strong digital presence", "engages with its audience online". It states that something exists. It gives no fact.

**Before**
> The bakery maintains an active presence on social media.

**After**
> The bakery posts its daily bread list on Instagram.

Cut the sentence if you have no concrete detail.

### W3. "X and Y" headings

Look for headings that join two nouns: "Awards and recognition", "Background and history", "Challenges and opportunities". The pair is a template, and the section often has one real item.

**Before**
> ## Awards and recognition
> The studio won one regional prize in 2022.

**After**
> ## Awards
> The studio won one regional prize in 2022.

### W4. A topic defined as a named thing

Look for openings that treat a list, a broad theme or a title as an entity: "X refers to", "X is a curated compilation of", "This list covers". The writer describes the label. The writer does not describe the subject.

**Before**
> The list of bridges in Norway refers to a compilation of notable bridges in the country.

**After**
> Norway has more than 1,000 road bridges. The longest is the Hardanger Bridge.

### W5. Corrective hedges (2026 form)

Look for hedges that correct a reading nobody offered: "should be treated as a preliminary result rather than a finding", "does not by itself establish", "should be distinguished from", "is still undergoing testing rather than validated".

Why it reads as AI: the hedge sounds careful but sets a limit nobody asked about. Keep it only when the limit is real and the reader would otherwise misread the claim. Then say exactly what is missing.

**Before**
> The result should be treated as an early signal rather than a conclusion, and it does not by itself establish a causal link.

**After**
> Only 12 patients took part, so the result may not hold in a larger group.

### W6. Source-availability hedges

Look for "based on available information", "while specific details are limited", "is not widely documented", "in the provided sources", "details are scarce". Older variants (2023 and 2024) are "it is important to note that" and "it is crucial to differentiate".

If the gap matters, say which source is silent. If it does not matter, cut it. Do not guess a reason for the gap.

**Before**
> Based on available information, the festival began in the 1980s, although specific details are limited.

**After**
> The festival began in the 1980s. The town archive has no record of the first year.

### W7. Unfilled placeholders

Look for brackets and notes the writer never filled in: "[Your Name]", "[Describe the feature]", "(Add URL here)", "(If available)", "[Company]". Find each one and fill it with a real value, or ask the user for it. If you cannot, remove the line. Never leave one in finished text.

### W8. Markup in the wrong place, leaked citations and tracking tags

Look for Markdown syntax in a plain-text target (asterisks, pound signs, backticks in an email or a form field). Also look for citation residue from a tool, such as `contentReference[oaicite:0]` or numbered markers with no list behind them. Also look for links that end in tracking tags such as `?utm_source=chatgpt.com`.

Remove the markup that will not render. Strip the tracking tag from the URL and keep the rest of the link. Check that the link still works.

**Before**
> See **the report** (https://example.com/report?utm_source=chatgpt.com) for details.

**After**
> See the report (https://example.com/report) for details.

### W9. Mid-2026 vocabulary

Humanizer pattern 12 lists the older words. Models from mid-2026 lean on another set: "challenge", "clearer", "dependable", "echoed", "foster", "leverage", "matters", "multifaceted", "practical", "prioritize", "quietly", "steady", "universally". One model family also overuses "causal", "empirical" and "correlate". Treat a cluster as a sign. One word is not.

**Before**
> A practical, dependable approach helps teams prioritize what matters and foster steady progress.

**After**
> Fix the three slowest queries first. Each one costs the team about an hour a day.

### W10. Uniform short sentences

Some 2026 models avoid dashes and write many sentences of 8 to 20 words, each ending in a period, with a comma in nearly each one. The length barely changes across a paragraph. Dash removal alone does not fix this. Join some sentences, drop filler ones and let a long or very short sentence appear where the content calls for it. This sign needs a second sign to count.

### W11. Elegant variation (weak)

Look for the same subject renamed in each sentence: "the company", "the firm", "the organization", "the enterprise", "the group". A human editor would repeat the name or use "it". Use one name per subject. Non-native writers often vary words on purpose, so this sign gives many false positives. Treat it as a minor sign.

**Before**
> The museum opened in May. The institution drew 9,000 visitors. The cultural venue then closed for repairs.

**After**
> The museum opened in May and drew 9,000 visitors. It then closed for repairs.

### W12. Emoji and labels at the start of list items

Look for an emoji at the start of each bullet or heading, and bullets that begin with a bold label and a colon. Humanizer patterns 19 and 20 cover bold and decorative headings. This pattern covers the same habit inside lists: each item repeats a label that the sentence already says.

**Before**
> - ✅ **Speed:** The new build is faster.
> - 🔒 **Security:** Tokens now expire after one hour.

**After**
> The new build is faster. Tokens now expire after one hour.

Keep emoji or labels when they mark status or help the reader compare options.

## Additions to humanizer patterns

- Pattern 1 (not X but Y): the 2026 corrective form is "Y rather than X" ("a tool for learning rather than a tool for grading"). Check each one. Keep it only if someone really held the other view.
- Pattern 12 (overused AI words): add "boasts", "bolstered", "deep dive", "garner", "interplay", "meticulous", "vibrant", and "additionally" at the start of a sentence. Add the W9 list.
- Pattern 13 (inflated significance): add these phrases: "setting the stage for", "marks a shift", "key turning point", "evolving landscape", "focal point", "indelible mark", "deeply rooted", "has shaped discussions about", "raises broader questions". Also check the formulaic ending "Despite its X, it faces several challenges ... future prospects remain bright". It names a challenge in general terms and closes with vague hope. Replace it with one real problem and what is being done about it, or cut it.
- Pattern 14 (vague connection): add "in connection with" and "in association with".
- Pattern 17 (borrowed authority): the Wikipedia form is notability by listing coverage: "has been featured in local, regional and national outlets", "independent coverage". Name one outlet and what it reported, or cut the line. Add vague attribution: "experts argue", "observers have cited", "industry reports", and "several sources" when only one source exists.
- Pattern 18 (avoiding is/are/has): add "represents", "functions as" and "refers to".
- Pattern 22 (chatbot residue): add "Certainly!", "Of course!", "Here is a ...", "Would you like me to ...", and notes such as "check before publishing".
- Pattern 23 (knowledge-limit disclaimers): see W6 for more forms.

## Signs of human writing (guide for rewrites)

Models avoid these forms. Use them where they fit, as a pattern across the text and not in every sentence.

- Plain "there is" and "it has" where the draft says "features" or "boasts".
- Plain verbs: "wrote" for "authored", "used" for "utilized", "died" for "passed away".
- Definite claims and superlatives when the source supports them: "the only", "the first".
- Everyday qualifiers: "very", "perhaps", "tends to".
- Some plain, slightly wordy phrases: "in order to", "the fact that".

Do not add these by rule. Add them only when they match what the writer means.

## Sources

Ideas come from Wikipedia's [Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing), as of November 2026. The wording, examples and structure here are paraphrased and original. Skipped on purpose: signs that apply only to Wikipedia (citation formats, templates, edit summaries, talk pages, account behavior). Wikipedia text is CC BY-SA 4.0.
