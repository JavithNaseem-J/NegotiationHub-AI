import type { EmblemKind } from '../components/DimensionEmblems';

export interface ProblemBeat {
  id: EmblemKind;
  pillPrimary: string;
  pillSecondary: string;
  title: string;
  detail: string;
}

export interface FaqEntry {
  question: string;
  answer: string;
}

export const PROBLEM_SECTION = {
  heading: 'The Problem',
  pillPrimary: 'Manual RFQs',
  pillSecondary: 'Break at scale',
  lead:
    'Small purchases can still send buyers chasing suppliers across email threads. NegotiationHub AI brings price, delivery and payment into one comparison, with the commercial limits and final decision set by the buyer.',
} as const;

export const PROBLEM_BEATS: ReadonlyArray<ProblemBeat> = [
  {
    id: 'price',
    pillPrimary: 'Price',
    pillSecondary: 'Target & ceiling',
    title: 'Every quote moves toward your target',
    detail:
      'Competing suppliers push unit cost down in parallel while hard price caps reject any quote above your ceiling.',
  },
  {
    id: 'delivery',
    pillPrimary: 'Delivery',
    pillSecondary: 'Committed lead time',
    title: 'Faster shipping without hidden markup',
    detail:
      'Suppliers commit exact fulfillment days upfront so speed and unit cost balance cleanly—and late offers never slip through.',
  },
  {
    id: 'payment',
    pillPrimary: 'Payment',
    pillSecondary: 'Cash-flow policy',
    title: 'Net terms ranked on your rules',
    detail:
      'Working-capital terms from Net-60 to upfront are scored deterministically before anything reaches your final award screen.',
  },
];

export const FAQ_SECTION = {
  pill: 'FAQ',
  heading: 'Questions, answered',
  intro:
    'Clear answers on buyer control, supplier privacy, and how the public demonstration works.',
  items: [
    {
      question: 'Does the AI award a contract?',
      answer:
        'No. The buyer makes every award decision. The workflow pauses at a human-in-the-loop checkpoint once eligible offers are scored and ready for review.',
    },
    {
      question: 'What happens if every offer fails a rule?',
      answer:
        'The RFQ reaches No Deal cleanly. The buyer can inspect the closest rejected offers and launch a linked retry with revised constraints.',
    },
    {
      question: 'What can a supplier see?',
      answer:
        'A vendor credential opens a single supplier seat scoped strictly to its own conversation and offer. Buyer ceilings and competing offers stay isolated in the buyer workspace.',
    },
    {
      question: 'Does the public demonstration call a live model?',
      answer:
        'Yes. AI supplier conversations use live Cerebras inference. Demo scenarios and supplier personas are synthetic; the public demonstration does not contact real suppliers.',
    },
  ] satisfies ReadonlyArray<FaqEntry>,
} as const;
