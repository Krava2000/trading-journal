"use client";
import { useCallback, useState } from "react";
import api from "@/lib/api";
import { notifyError, notifySuccess } from "@/lib/errors";
import { localDayKey } from "@/lib/shutdown";

/**
 * Download the signed-in user's whole dataset (GET /export/all → ZIP).
 * Always the user's OWN data: the mentor `student_id` the api interceptor adds
 * to GETs is ignored by that endpoint.
 */
export function useDataExport() {
  const [loading, setLoading] = useState(false);

  const download = useCallback(async () => {
    setLoading(true);
    try {
      // No timeout: an account with years of screenshots can take a while to pack.
      const res = await api.get<Blob>("/export/all", { responseType: "blob", timeout: 0 });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `dnevnik-trade-export-${localDayKey(new Date())}.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      // Give the browser time to start the save before freeing the blob.
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      notifySuccess("shutdown.exportDone");
    } catch (e) {
      notifyError(e);
    } finally {
      setLoading(false);
    }
  }, []);

  return { download, loading };
}
