// Runs dashboard/src/composables/heroMedia.js for tests/test_landing_page_card_image.py.
// stdin: { cases: [{ page, automatic }], thumbs: [{ url, posters }] }
// stdout: { cards: [url], heroes: [url], thumbs: [url], kinds: [{ video, embed }] }
import { heroPicture, isEmbed, isVideo, mediaThumb, pageCardImage } from "../dashboard/src/composables/heroMedia.js";

let text = "";
for await (const chunk of process.stdin) text += chunk;
const { cases = [], thumbs = [] } = JSON.parse(text);
process.stdout.write(JSON.stringify({
  cards: cases.map((one) => ("automatic" in one ? pageCardImage(one.page, one.automatic) : pageCardImage(one.page))),
  heroes: cases.map((one) => heroPicture(one.page)),
  thumbs: thumbs.map((one) => ("posters" in one ? mediaThumb(one.url, one.posters) : mediaThumb(one.url))),
  kinds: thumbs.map((one) => ({ video: isVideo(one.url), embed: isEmbed(one.url) })),
}));
