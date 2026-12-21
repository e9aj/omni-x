import { prepareRecoveredScreenHandoff, type RecoveredScreenDraft } from "./screen-recovered-draft";
import { recoveredScreenChatBlock, type RecoveredScreenChatReview } from "./screen-recovered-chat-binding";

export {
  recoveredScreenChatMatches, stageRecoveredScreenChat,
  type RecoveredScreenChatBinding, type RecoveredScreenChatReview,
} from "./screen-recovered-chat-binding";

export function prepareRecoveredScreenChat(draft: RecoveredScreenDraft): RecoveredScreenChatReview {
  const checked = prepareRecoveredScreenHandoff(draft);
  return { revision: checked.revision, checkpointSha256: checked.checkpointSha256, text: checked.text, block: recoveredScreenChatBlock(checked.text) };
}

export function recoveredScreenChatReviewMatches(review: RecoveredScreenChatReview, draft: RecoveredScreenDraft): boolean {
  try {
    const checked = prepareRecoveredScreenChat(draft);
    return review.revision === checked.revision && review.checkpointSha256 === checked.checkpointSha256 &&
      review.text === checked.text && review.block === checked.block;
  } catch { return false; }
}
