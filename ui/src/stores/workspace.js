import { defineStore } from "pinia";
import { api } from "../api";
import { getActive, setActive } from "../lib/workspace";

export const useWorkspaces = defineStore("workspaces", {
  state: () => ({ list: [], active: getActive(), migration: null, loaded: false }),
  getters: {
    current: s => s.list.find(w => w.id === s.active) || s.list[0] || null,
    several: s => s.list.length > 1,
  },
  actions: {
    async load() {
      const j = await api("/api/workspaces");
      this.list = j.workspaces.filter(w => !w.archived);
      this.migration = j.migration;
      // a remembered workspace that is gone (archived, or another laptop's) falls back to the first one
      if (!this.list.some(w => w.id === this.active)) { this.active = this.list[0] ? this.list[0].id : ""; setActive(this.active); }
      this.loaded = true;
    },
    // Switching reloads the app: nothing from the old workspace can stay on screen.
    switchTo(id) {
      if (id === this.active) return;
      setActive(id);
      location.reload();
    },
    async create(name) { const j = await api("/api/workspaces/create", { name }); await this.load(); return j; },
    async seen() { await api("/api/workspaces/migration-seen", {}); if (this.migration) this.migration.seen = true; },
  },
});
