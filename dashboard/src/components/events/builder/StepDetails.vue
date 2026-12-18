<template>
  <section class="wizard-panel">
    <label class="offer-field">
      <span>Webinar title</span>
      <input v-model.trim="state.form.title" type="text" placeholder="e.g. Build a $10K/month newsletter in 90 days" />
    </label>
    <label class="offer-field">
      <span>Description <small>(optional)</small></span>
      <textarea v-model.trim="state.form.description" rows="3"></textarea>
    </label>
    <div class="offer-field">
      <span>Cover image <small>(optional)</small></span>
      <small>Used on the registration page and in the confirmation.</small>
      <ImageUploadField v-model="state.answers.cover_image" :ratios="imageRatios.asset.product" :uploader="uploadCover"
                        bake label="Upload image" alt="Cover image preview" />
    </div>
    <p class="wizard-lede">What is this webinar for?</p>
    <div class="wizard-choice-list">
      <WizardChoiceCard title="Sell a product or service" description="The Sales step is switched on."
                        :selected="state.goal === 'sell'" @select="state.goal = 'sell'" />
      <WizardChoiceCard title="Generate leads and educate" description="No offers unless you add one."
                        :selected="state.goal === 'educate'" @select="state.goal = 'educate'" />
    </div>
  </section>
</template>

<script setup>
import { inject } from "vue";
import imageRatios from "../../../../../src/stripe_link/image_ratios.json";
import { uploadImage } from "../../../api/uploads";
import { recordImageDims } from "../../../utils/imageDims";
import ImageUploadField from "../../shared/ImageUploadField.vue";
import WizardChoiceCard from "../../shared/WizardChoiceCard.vue";

const { state } = inject("webinarBuilder");

// The registration product's image: the same upload, crop and recorded dimensions a product image gets.
async function uploadCover(file) {
  const result = await uploadImage(file, { basePrefix: "products" });
  recordImageDims(state.answers.cover_dims, result.url, result.dims);
  return result;
}
</script>
