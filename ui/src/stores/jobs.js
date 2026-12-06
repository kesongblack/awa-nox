import { defineStore } from "pinia";
import { ref } from "vue";
import { api, sleep } from "../api";
import { useApp } from "./app";

// Scheduled jobs: reports the laptop writes on a schedule with the local model.
export const useJobs = defineStore("jobs", () => {
  const app = useApp();
  const jobs = ref([]), topics = ref([]), models = ref([]), err = ref("");
  let watching = false;

  async function load() {
    try { const j = await api("/api/jobs"); jobs.value = j.jobs; topics.value = j.topics; models.value = j.models; err.value = ""; }
    catch (e) { err.value = e.message; }
    if (jobs.value.some(j => j.running)) watch();
    return jobs.value;
  }
  // While a job is running, check back until it is done, then refresh what the Today screen shows.
  async function watch() {
    if (watching) return;
    watching = true;
    try {
      while (jobs.value.some(j => j.running)) { await sleep(3000); await load(); }
      await app.load().catch(() => {});
    } finally { watching = false; }
  }
  async function save(job) { const r = await api("/api/job", { job }); jobs.value = r.jobs; return r.job; }
  async function remove(id) { jobs.value = (await api("/api/job/delete", { id })).jobs; }
  async function runNow(id) {
    await api("/api/job/run", { id });
    const j = jobs.value.find(x => x.id === id); if (j) j.running = true;
    watch();
  }
  async function toggle(job) { await save({ ...job, enabled: !job.enabled }); }
  return { jobs, topics, models, err, load, save, remove, runNow, toggle };
});
