// Talk screen preferences, kept on this device only.
export const getBarge = () => localStorage.getItem("awa.talk.barge") !== "0";            // allow interrupting Nox by voice (default on)
export const setBarge = on => localStorage.setItem("awa.talk.barge", on ? "1" : "0");
export const getTimings = () => localStorage.getItem("awa.talk.timings") === "1";        // show the latency line (default off)
export const setTimings = on => localStorage.setItem("awa.talk.timings", on ? "1" : "0");
