/**
 * Runtime configuration.
 *
 * apiBase:
 *   ""  -> API di origin yang sama (deployment Vercel).
 *   "https://project.vercel.app" -> frontend statis (GitHub Pages) memakai API
 *   Vercel tersebut. Tanpa API, aplikasi tetap berjalan dalam mode AI-only
 *   (Gemini dipanggil langsung dari browser).
 */
window.OCCURRENCE_CONFIG = {
  apiBase: "",
};
