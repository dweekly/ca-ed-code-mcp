/**
 * Reading and presenting the section files that corpus/build.py writes.
 *
 * A section file holds every version the Legislature publishes for one section number. The
 * source data never says which version applies today, and it includes text that has not taken
 * effect yet. So nothing here picks a version: each one is shown with the dates that decide
 * whether it applies, worked out against today's date in California.
 */

export interface SectionVersion {
  id: string;
  /** YYYY-MM-DD, or null for older enactments that carry no date. */
  effective_date: string | null;
  /** Dates the history note states plainly for the whole section, YYYY-MM-DD. */
  operative_date: string | null;
  inoperative_date: string | null;
  repeal_date: string | null;
  /**
   * True when the history note holds anything besides plain dates and routine enactment
   * lines: a condition, a date for part of the section, a pointer to another version, or
   * a wording the build has never seen.
   */
  read_history: boolean;
  /**
   * True when the section's own text speaks about when it, or the article, chapter or
   * part holding it, starts, stops or is repealed.
   */
  read_text: boolean;
  history: string;
  /** Headings from the top of the code down to this section's article. */
  hierarchy: string[];
  text: string;
}

export interface SectionFile {
  schema: number;
  code: string;
  code_name: string;
  section: string;
  url: string;
  versions: SectionVersion[];
  source: {
    publisher: string;
    archive_url: string | null;
    /** HTTP date the Legislature last rebuilt the archive. */
    archive_last_modified: string | null;
    archive_etag: string | null;
  };
}

/**
 * Warn when the archive behind the files is older than this many days. The Legislature
 * rebuilds it every Sunday and the refresh job runs weekly, so 21 days means three missed
 * refreshes in a row. Heuristic.
 */
export const STALE_AFTER_DAYS = 21;

const MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December'
];

/**
 * Turn what a caller typed into the section number used in file names, or null if it is not
 * one. Accepts "44238.5", "44238.5.", "§ 44238.5" and "Section 44238.5".
 */
export function normalizeSection(input: unknown): string | null {
  if (typeof input !== 'string' && typeof input !== 'number') return null;
  const section = String(input)
    .trim()
    .replace(/^(§+|sec(tion)?\.?)\s*/i, '')
    .replace(/\.$/, '');
  return /^\d+(\.\d+){0,2}$/.test(section) ? section : null;
}

/** Today's date in California as YYYY-MM-DD. Statutory dates are California dates. */
export function californiaDate(now: Date): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Los_Angeles',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit'
  }).format(now);
}

/** "2027-07-01" -> "July 1, 2027". */
export function longDate(iso: string): string {
  const [year, month, day] = iso.split('-').map(Number);
  return `${MONTHS[month - 1]} ${day}, ${year}`;
}

/**
 * Plain statements about whether a version applies on `today` (YYYY-MM-DD), drawn from its
 * dates and the two flags the build sets. An empty list means the build found nothing that
 * points away from it applying; it is not a finding that the version is the one in force.
 */
export function versionStatus(version: SectionVersion, today: string): string[] {
  const status: string[] = [];
  if (version.effective_date && version.effective_date > today) {
    status.push(`NOT YET IN EFFECT: takes effect ${longDate(version.effective_date)}.`);
  }
  if (version.operative_date && version.operative_date > today) {
    status.push(`NOT YET OPERATIVE: becomes operative ${longDate(version.operative_date)}.`);
  }
  if (version.inoperative_date) {
    status.push(
      version.inoperative_date > today
        ? `Becomes inoperative ${longDate(version.inoperative_date)}.`
        : `INOPERATIVE since ${longDate(version.inoperative_date)}.`
    );
  }
  if (version.repeal_date) {
    status.push(
      version.repeal_date > today
        ? `Scheduled for repeal ${longDate(version.repeal_date)}.`
        : `REPEALED as of ${longDate(version.repeal_date)}.`
    );
  }
  if (version.read_history) {
    status.push(
      'Its history note says more about when or whether it applies than these dates show. ' +
        'Read the note.'
    );
  }
  if (version.read_text) {
    status.push(
      'Its own text appears to set terms for when it starts, stops or is repealed. Read ' +
        'the text for those terms.'
    );
  }
  return status;
}

/** Days between the archive's last rebuild and `now`, or null when the date is missing. */
export function archiveAgeDays(file: SectionFile, now: Date): number | null {
  const stamp = file.source.archive_last_modified;
  const built = stamp ? Date.parse(stamp) : NaN;
  if (Number.isNaN(built)) return null;
  return Math.floor((now.getTime() - built) / 86_400_000);
}

/** The text an MCP client receives for one section. */
export function formatSection(file: SectionFile, now: Date): string {
  const today = californiaDate(now);
  const total = file.versions.length;
  const lines: string[] = [`California ${file.code_name} section ${file.section}`];

  if (total > 1) {
    lines.push(
      `The Legislature publishes ${total} versions of this section number and does not mark ` +
        'which one applies. Use each version\'s status and history note to decide.'
    );
  }

  if (file.versions.every((v) => v.effective_date !== null && v.effective_date > today)) {
    lines.push(
      'No version published here is in effect yet. If this section existed before, its ' +
        'earlier text is no longer in the Legislature\'s data; check the official page.'
    );
  }

  file.versions.forEach((version, index) => {
    lines.push('');
    if (total > 1) lines.push(`=== Version ${index + 1} of ${total} ===`);
    const status = versionStatus(version, today);
    if (status.length > 0) lines.push(`Status as of ${today}: ${status.join(' ')}`);
    if (version.history) lines.push(`History: ${version.history}`);
    if (version.hierarchy.length > 0) lines.push(`Location: ${version.hierarchy.join(' > ')}`);
    lines.push('', version.text);
  });

  lines.push('');
  const age = archiveAgeDays(file, now);
  const dated = file.source.archive_last_modified
    ? `archive last rebuilt ${file.source.archive_last_modified}`
    : 'archive date unknown';
  lines.push(
    `Source: ${file.source.publisher} bulk data, ${dated}. Public domain ` +
      `(Gov. Code 10248.5). Official page: ${file.url}`
  );
  if (age === null || age > STALE_AFTER_DAYS) {
    lines.push(
      age === null
        ? 'WARNING: the age of this copy is unknown. Check the official page for recent changes.'
        : `WARNING: this copy is ${age} days old. Check the official page for recent changes.`
    );
  }
  return lines.join('\n');
}
