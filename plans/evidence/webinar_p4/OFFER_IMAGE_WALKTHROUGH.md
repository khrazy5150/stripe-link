# After-registration offer image: signed-in walkthrough (DEV)

For the author. It covers the one part of the offer-image setting (plan §24.7) that could not be checked
without a dashboard session: the control in the Offers editor, and that what it saves is what it shows
again. About ten minutes. Nothing here takes a payment.

**Where:** `https://sandbox.juniorbay.com`, signed in, **Test** mode.
**Offer:** "Journey class: offer image (DEV TEST P4)" (`offer_P4imgDev1`).
**Its after-registration product:** "Pictured Workbook (DEV TEST P4)", which has a portrait product image.
**Its public page:** `https://dev-test.juniorbay.com/published/0cJobcK1YBM`.

The offer is currently saved with a **custom** image (a square test picture), left there by the browser
checks of §24.7.

A published page is not re-rendered when an offer is saved (§24.7, note 3). To see a saved choice on the
public page, tell Claude which step you are on and the page will be re-rendered, or unpublish and publish
the page "Journey class: offer image (DEV TEST P4)" in Landing Pages. Steps 2, 4, 6 and 8 need this; the
others do not.

**Wait before you look.** Publishing takes a few seconds to reach the public page (2 to 5 seconds when
measured, plan §24.11). After publishing, wait ten seconds, then **reload** the public page before you
register. A page opened sooner, or left open from the step before, is the previous version and shows the
previous image.

| # | Do | Expect | Result |
|---|---|---|---|
| 1 | Offers → open the offer above for editing. Scroll to **After-registration offer**. | The section is there, says it is shown once to people who have just registered, and names Pictured Workbook. Under "Offer image (Optional)" a preview of the square custom image, with **Select or upload an image**, **Crop**, **Use existing product image** and **Remove image**. | |
| 2 | Change nothing. (Public page, after a re-render: register with any test address.) | The offer shows name, description, the **square** image, $2.00, the button. | |
| 3 | Press **Use existing product image**. | The portrait product image appears with "Using the product's image. It follows the product if you change it there." **Use existing product image** is no longer offered; **Remove image** is. Save the offer; it saves without an error. | |
| 4 | Close the editor, reload the browser tab, open the offer again. (Public page after a re-render.) | Still the product's image and the same sentence: the choice persisted. The public offer shows the **portrait** image, whole, between the description and the price. | |
| 5 | Press **Remove image**. Save. | The preview goes; the line "No image: the offer shows its name, description and price only." appears; **Use existing product image** is offered again. | |
| 6 | Reload, open the offer again. (Public page after a re-render.) | Still no image. The public offer is text only, with no empty box where the image was. | |
| 7 | Press **Select or upload an image** and choose any picture from your computer. The cropper opens: apply it or cancel it. Save. | The uploaded picture is previewed; **Use existing product image** and **Remove image** are both offered. | |
| 8 | Reload, open the offer again. (Public page after a re-render.) | The uploaded picture is still there. The public offer shows it, whole, between the description and the price. | |
| 9 | Open any offer that is **not** a registration offer (an ordinary product offer). | No "After-registration offer" section. | |
| 10 | Finish by pressing **Use existing product image** on the test offer and saving. | The test offer is left on the product's image. | |

**What to report:** the result column, and a screenshot of the section in steps 3, 5 and 7. Screenshots
that show an email address or the account menu are not needed and are not kept in the repository.

**Known limits, so they are not mistaken for defects:**

- There is no media library to browse: the image control is the same upload-and-crop field the Services
  and Landing Pages screens use (§24.7, note 1).
- After a reload a custom image can be replaced but not re-cropped (§24.7, note 5).
- An offer whose after-registration product has no image shows "This product has no image yet, so the
  offer shows text only." in step 3 instead of a preview.
