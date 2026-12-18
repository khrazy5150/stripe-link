<template>
  <section class="wizard-panel">
    <!-- The recording field says uploading, processing, ready or failed itself (§15.3-1). A draft can be
         saved while it is still processing; publishing waits for it. -->
    <!-- The field owns the recording's LENGTH too (`:form`): read from the file, or typed when the
         browser cannot read it (§25.13). -->
    <VideoUploadField v-model="state.form.video_url" :form="state.form" @uploading="setUploading"
                      @status="(value) => (status = value)" />
    <p v-if="status === 'processing'" class="field-note">
      You can keep going while the recording is processed. Publishing waits until it is ready.
    </p>
    <div class="offer-two-column">
      <label class="offer-field">
        <span>Late arrivals</span>
        <select v-model.number="state.form.late_join_minutes">
          <option :value="0">Anyone can join at any point</option>
          <option v-for="n in [5, 10, 15, 30]" :key="n" :value="n">Up to {{ n }} minutes in</option>
        </select>
      </label>
    </div>
    <label class="offer-field">
      <span>Replay</span>
      <select v-model.number="state.form.replay_days">
        <option :value="0">No replay</option>
        <option v-for="n in [1, 2, 3, 7, 30]" :key="n" :value="n">
          Registrants can replay for {{ n }} day{{ n === 1 ? "" : "s" }} afterwards
        </option>
      </select>
    </label>

    <div class="composition-subhead">When does it run?</div>
    <!-- The Events editor's own schedule fields, with its own server-computed list of the next sessions.
         Seats and sessions shown are asked on the next step. -->
    <ScheduleEditor :form="state.form" :registration-fields="false" :default-zone="defaultZone" />
  </section>
</template>

<script setup>
import { inject, ref } from "vue";
import VideoUploadField from "../../shared/VideoUploadField.vue";
import ScheduleEditor from "../ScheduleEditor.vue";

const { state, defaultZone, setUploading } = inject("webinarBuilder");
const status = ref("");
</script>
