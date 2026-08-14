export type IncrementalMarkdown = {
  completedBlocks: string[];
  tail: string;
};

function findOpenFenceStart(markdown: string): number | null {
  const fences = markdown.matchAll(/```/g);
  let openFenceStart: number | null = null;

  for (const fence of fences) {
    if (openFenceStart === null) {
      openFenceStart = fence.index;
    } else {
      openFenceStart = null;
    }
  }

  return openFenceStart;
}

/**
 * Keeps only finalized paragraphs in completedBlocks so streaming markdown can
 * re-render the growing tail without invalidating stable rendered blocks.
 */
export function splitIncrementalMarkdown(markdown: string): IncrementalMarkdown {
  const openFenceStart = findOpenFenceStart(markdown);
  const boundary = openFenceStart ?? markdown.length;
  const delimiterIndex = markdown.lastIndexOf("\n\n", boundary - 1);

  if (delimiterIndex === -1) {
    return { completedBlocks: [], tail: markdown };
  }

  const completedText = markdown.slice(0, delimiterIndex);
  return {
    completedBlocks: completedText ? completedText.split("\n\n") : [],
    tail: markdown.slice(delimiterIndex + 2),
  };
}
