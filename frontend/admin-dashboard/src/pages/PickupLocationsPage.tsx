import { useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, Check, CirclePlus, MapPin, Pencil, RefreshCw, X } from "lucide-react";

import {
  createPickupLocation,
  getPickupLocations,
  updatePickupLocation,
  type PickupLocation,
  type PickupLocationInput,
} from "../api/products";
import { useAuth } from "../auth/AuthProvider";
import { useLocale } from "../i18n/LocaleProvider";

const EMPTY_FORM: PickupLocationInput = {
  name: "",
  address: "",
  latitude: "",
  longitude: "",
  is_active: true,
};

export function PickupLocationsPage() {
  const { t } = useLocale();
  const { tokens } = useAuth();
  const [locations, setLocations] = useState<PickupLocation[]>([]);
  const [form, setForm] = useState<PickupLocationInput>(EMPTY_FORM);
  const [editing, setEditing] = useState<PickupLocation | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function loadLocations() {
    if (!tokens?.access) {
      setError("Your session expired. Sign in again to manage pickup locations.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setLocations(await getPickupLocations(tokens.access));
    } catch (caughtError) {
      setError(caughtError instanceof Error ? caughtError.message : "Could not load pickup locations.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void loadLocations(); }, [tokens?.access]);

  function openCreate() {
    setEditing(null);
    setForm(EMPTY_FORM);
    setFormOpen(true);
    setError(null);
    setNotice(null);
  }

  function openEdit(location: PickupLocation) {
    setEditing(location);
    setForm({
      name: location.name,
      address: location.address,
      latitude: location.latitude,
      longitude: location.longitude,
      is_active: location.is_active,
    });
    setFormOpen(true);
    setError(null);
    setNotice(null);
  }

  function closeForm() {
    setFormOpen(false);
    setEditing(null);
    setForm(EMPTY_FORM);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tokens?.access) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const payload = {
        ...form,
        latitude: Number(form.latitude).toFixed(6),
        longitude: Number(form.longitude).toFixed(6),
      };
      const saved = editing
        ? await updatePickupLocation(tokens.access, editing.id, payload)
        : await createPickupLocation(tokens.access, payload);
      setLocations((current) => {
        const next = editing
          ? current.map((item) => item.id === saved.id ? saved : item)
          : [...current, saved];
        return next.sort((a, b) => a.name.localeCompare(b.name));
      });
      setNotice(editing ? "Pickup location changes saved." : "Pickup location created.");
      closeForm();
    } catch (caughtError) {
      setError(caughtError instanceof Error ? caughtError.message : "Could not save this pickup location.");
    } finally {
      setSaving(false);
    }
  }

  async function toggleActive(location: PickupLocation) {
    if (!tokens?.access) return;
    setError(null);
    try {
      const saved = await updatePickupLocation(tokens.access, location.id, { is_active: !location.is_active });
      setLocations((current) => current.map((item) => item.id === saved.id ? saved : item));
    } catch (caughtError) {
      setError(caughtError instanceof Error ? caughtError.message : "Could not update this pickup location.");
    }
  }

  return (
    <>
      <div className="dashboard-intro">
        <div>
          <p className="eyebrow">{t("Delivery network / Seller origins")}</p>
          <h1 className="page-title">{t("Pickup locations")}</h1>
          <p className="page-description">{t("Set the seller or store addresses where couriers collect items before delivering orders to a locker.")}</p>
        </div>
        <div className="products-page-actions">
          <button className="icon-text-button" type="button" onClick={() => void loadLocations()} disabled={loading}><RefreshCw size={16} /> {t("Refresh")}</button>
          <button className="primary-action-button" type="button" onClick={openCreate}><CirclePlus size={16} /> {t("Add pickup location")}</button>
        </div>
      </div>

      {error && <div className="scope-note error-note" role="alert"><AlertTriangle size={16} /><span>{error}</span></div>}
      {notice && <div className="products-notice" role="status"><Check size={16} /><span>{t(notice)}</span></div>}

      {formOpen && (
        <section className="product-form-panel" aria-labelledby="pickup-location-form-title">
          <div className="product-form-heading">
            <div><p className="eyebrow">{t("Seller origin")}</p><h2 id="pickup-location-form-title">{t(editing ? "Edit pickup location" : "New pickup location")}</h2></div>
            <button className="icon-button" type="button" aria-label={t("Close form")} onClick={closeForm}><X size={17} /></button>
          </div>
          <form className="pickup-location-form" onSubmit={handleSubmit}>
            <label className="product-form-field"><span>{t("Location name")}</span><input required maxLength={255} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder={t("Example: Downtown seller")}/></label>
            <label className="product-form-field"><span>{t("Address")}</span><input required value={form.address} onChange={(event) => setForm({ ...form, address: event.target.value })} /></label>
            <label className="product-form-field"><span>{t("Latitude")}</span><input required type="number" min="-90" max="90" step="0.000001" value={form.latitude} onChange={(event) => setForm({ ...form, latitude: event.target.value })} /></label>
            <label className="product-form-field"><span>{t("Longitude")}</span><input required type="number" min="-180" max="180" step="0.000001" value={form.longitude} onChange={(event) => setForm({ ...form, longitude: event.target.value })} /></label>
            <label className="product-active-toggle"><input type="checkbox" checked={form.is_active} onChange={(event) => setForm({ ...form, is_active: event.target.checked })} /><span><strong>{t("Active for new products")}</strong><small>{t("Existing orders keep the pickup address saved when they were created.")}</small></span></label>
            <div className="product-form-actions"><button className="icon-text-button" type="button" onClick={closeForm} disabled={saving}>{t("Cancel")}</button><button className="primary-action-button" type="submit" disabled={saving}>{t(saving ? "Saving..." : editing ? "Save changes" : "Create location")}</button></div>
          </form>
        </section>
      )}

      <section className="products-catalogue-panel" aria-labelledby="pickup-locations-heading">
        <div className="products-panel-heading"><div><h2 id="pickup-locations-heading">{t("Seller and store origins")}</h2><p>{loading ? t("Loading pickup locations...") : `${locations.length} ${t("locations")}`}</p></div></div>
        {loading ? <div className="products-empty-state"><RefreshCw size={21} /><strong>{t("Loading pickup locations...")}</strong></div> : locations.length === 0 ? <div className="products-empty-state"><MapPin size={22} /><strong>{t("No pickup locations yet")}</strong><span>{t("Create one, then assign it to the products sold from that address.")}</span></div> : (
          <div className="products-table-wrap"><table className="data-table products-table"><thead><tr><th>{t("Location")}</th><th>{t("Address")}</th><th>{t("Coordinates")}</th><th>{t("Status")}</th><th>{t("Actions")}</th></tr></thead><tbody>
            {locations.map((location) => <tr key={location.id}>
              <td><div className="category-name-cell"><MapPin size={16} /><strong>{location.name}</strong></div></td>
              <td>{location.address}</td>
              <td><code>{location.latitude}, {location.longitude}</code></td>
              <td><span className={`product-state ${location.is_active ? "product-state-active" : "product-state-inactive"}`}>{t(location.is_active ? "Active" : "Inactive")}</span></td>
              <td><div className="category-row-actions"><button className="category-toggle-button" type="button" onClick={() => openEdit(location)}><Pencil size={14} /> {t("Edit")}</button><button className="category-toggle-button" type="button" onClick={() => void toggleActive(location)}>{t(location.is_active ? "Deactivate" : "Reactivate")}</button></div></td>
            </tr>)}
          </tbody></table></div>
        )}
      </section>
    </>
  );
}
