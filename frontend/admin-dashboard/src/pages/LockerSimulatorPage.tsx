import { useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, Camera, CheckCircle2, DoorOpen, LockKeyhole, QrCode, X } from "lucide-react";

import { useAuth } from "../auth/AuthProvider";
import { useLocale } from "../i18n/LocaleProvider";
import {
  simulateCollectionClose,
  simulateCustomerPickupQrScan,
  simulateCourierQrScan,
  simulateDrawerClose,
  type SimulatedDepositCommand,
  type SimulatedDepositResult,
} from "../api/lockers";

export function LockerSimulatorPage() {
  const { t } = useLocale();
  const { tokens } = useAuth();
  const [token, setToken] = useState("");
  const [mode, setMode] = useState<"deposit" | "pickup">("deposit");
  const [command, setCommand] = useState<SimulatedDepositCommand | null>(null);
  const [result, setResult] = useState<SimulatedDepositResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  useEffect(() => {
    if (!scanning) return;
    let active = true;
    let stopScanner: (() => void) | undefined;
    const stopCamera = () => {
      stopScanner?.();
      stopScanner = undefined;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    };
    const initialize = async () => {
      try {
        if (!videoRef.current) throw new Error("Camera preview could not be started.");
        const { BrowserQRCodeReader } = await import("@zxing/browser");
        const reader = new BrowserQRCodeReader();
        const controls = await reader.decodeFromVideoDevice(undefined, videoRef.current, (result) => {
          const value = result?.getText().trim();
          if (!active || !value) return;
          active = false;
          setToken(value);
          setScanning(false);
          stopCamera();
          void submitToken(value);
        });
        stopScanner = () => controls.stop();
        if (!active) stopCamera();
      } catch (caught) {
        if (active) {
          const message = caught instanceof Error ? caught.message : "Could not access the camera.";
          setError(message.includes("Permission") || message.includes("NotAllowed")
            ? "Camera access was blocked. Allow camera access for this site, then try again."
            : message);
          setScanning(false);
        }
        stopCamera();
      }
    };
    void initialize();
    return () => {
      active = false;
      stopCamera();
    };
  }, [scanning]);

  async function submitToken(value: string) {
    if (!tokens?.access || !value.trim()) return;
    setBusy(true);
    setError(null);
    setCommand(null);
    setResult(null);
    try {
      setCommand(mode === "deposit"
        ? await simulateCourierQrScan(tokens.access, value.trim())
        : await simulateCustomerPickupQrScan(tokens.access, value.trim()));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "QR scan failed.");
    } finally {
      setBusy(false);
    }
  }

  function scan(event: FormEvent) {
    event.preventDefault();
    void submitToken(token);
  }

  async function closeDrawer() {
    if (!tokens?.access || !command) return;
    setBusy(true);
    setError(null);
    try {
      setResult(mode === "deposit"
        ? await simulateDrawerClose(tokens.access, command.order_public_id)
        : await simulateCollectionClose(tokens.access, command.order_public_id));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not confirm drawer closure.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="dashboard-intro">
        <div>
          <p className="eyebrow">{t("Locker device / Simulation")}</p>
          <h1 className="page-title">{t("Locker simulator")}</h1>
          <p className="page-description">{t("Simulate courier deposits and customer pickups using the locker QR workflow.")}</p>
        </div>
      </div>

      <div className="scope-note locker-sim-warning">
        <AlertTriangle size={17} />
        <span><strong>{t("Simulation mode")}</strong> — {t("Drawer motion is visual only. The backend validates the one-time QR and applies the real order workflow.")}</span>
      </div>

      {error && <div className="scope-note error-note"><AlertTriangle size={16} /><span>{error}</span></div>}
      {result && <div className="scope-note success-note"><CheckCircle2 size={16} /><span>{mode === "deposit" ? t("Deposit confirmed. The order is ready for customer pickup.") : t("Pickup confirmed. The order is collected and the drawer is available again.")}</span></div>}

      <section className="locker-sim-card">
        <div className="locker-sim-section-heading">
          <div className="locker-sim-icon"><QrCode size={20} /></div>
          <div>
            <h2>{mode === "deposit" ? t("Courier deposit QR") : t("Customer pickup QR")}</h2>
            <p>{mode === "deposit"
              ? t("Scan the courier's one-time QR to open the assigned drawer for parcel deposit.")
              : t("Scan the customer's one-time QR to open the assigned drawer for collection.")}</p>
          </div>
        </div>

        {!command && !result && (
          <form onSubmit={scan} className="locker-sim-form">
            <div className="locker-sim-mode-switch" role="group" aria-label={t("Locker operation")}>
              <button type="button" className={mode === "deposit" ? "is-active" : ""} onClick={() => { setMode("deposit"); setToken(""); setError(null); }}>
                {t("Courier deposit")}
              </button>
              <button type="button" className={mode === "pickup" ? "is-active" : ""} onClick={() => { setMode("pickup"); setToken(""); setError(null); }}>
                {t("Customer pickup")}
              </button>
            </div>
            <label htmlFor="courier-deposit-token">{t("One-time QR token")}</label>
            {!scanning ? (
              <button className="icon-text-button locker-sim-camera-button" type="button" onClick={() => { setError(null); setScanning(true); }}>
                <Camera size={16} /> {t("Scan with laptop camera")}
              </button>
            ) : (
              <div className="locker-sim-camera-frame">
                <video ref={videoRef} muted playsInline />
                <button className="icon-button" type="button" aria-label={t("Stop camera scan")} onClick={() => setScanning(false)}><X size={16} /></button>
                <span>{mode === "deposit" ? t("Point the camera at the courier QR") : t("Point the camera at the customer QR")}</span>
              </div>
            )}
            <textarea id="courier-deposit-token" value={token} onChange={(event) => setToken(event.target.value)} rows={3} autoComplete="off" />
            <button className="primary-button" type="submit" disabled={busy || !token.trim()}>
              <QrCode size={16} /> {busy ? t("Checking QR...") : mode === "deposit" ? t("Scan courier QR") : t("Scan customer QR")}
            </button>
          </form>
        )}

        {command && !result && (
          <div className="locker-sim-open-state">
            <div className="locker-sim-drawer is-open">
              <DoorOpen size={25} />
              <strong>{t("Drawer")} {command.drawer_number}</strong>
              <span>{t("Open — simulated")}</span>
            </div>
            <div className="locker-sim-command-copy">
              <strong>{t("Drawer command accepted")}</strong>
              <span>{command.locker_code} · {command.order_public_id.slice(0, 8)}</span>
              <p>{mode === "deposit"
                ? t("Place the parcel in the assigned drawer, then confirm that the door is closed.")
                : t("Collect the parcel from the assigned drawer, then confirm that the door is closed.")}</p>
            </div>
            <button className="primary-button" type="button" onClick={closeDrawer} disabled={busy}>
              <LockKeyhole size={16} /> {busy ? t("Confirming...") : mode === "deposit" ? t("Close drawer and confirm deposit") : t("Close drawer and confirm collection")}
            </button>
          </div>
        )}

        {result && (
          <div className="locker-sim-complete">
            <CheckCircle2 size={23} />
            <div><strong>{t("Drawer closed")}</strong><span>{t("Order status")}: {result.status.replaceAll("_", " ")} · {t("Drawer")} {result.drawer_number}</span></div>
            <button className="icon-text-button" type="button" onClick={() => { setToken(""); setCommand(null); setResult(null); }}>{t("Start another operation")}</button>
          </div>
        )}
      </section>
    </>
  );
}
