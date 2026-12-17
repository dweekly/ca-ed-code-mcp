import { describe, it, expect } from 'vitest';
import {
  SectionFile,
  SectionVersion,
  STALE_AFTER_DAYS,
  californiaDate,
  formatSection,
  longDate,
  normalizeSection,
  versionStatus
} from '../src/sections';

function version(overrides: Partial<SectionVersion> = {}): SectionVersion {
  return {
    id: 'EDC313.1',
    effective_date: '2020-01-01',
    operative_date: null,
    inoperative_date: null,
    repeal_date: null,
    read_history: false,
    read_text: false,
    history: 'Amended by Stats. 2019, Ch. 1, Sec. 1.',
    hierarchy: ['TITLE 1. GENERAL', 'CHAPTER 3. English Learners'],
    text: 'The rule.',
    ...overrides
  };
}

function file(versions: SectionVersion[], lastModified: string | null = 'Mon, 14 Dec 2026 05:22:27 GMT'): SectionFile {
  return {
    schema: 1,
    code: 'EDC',
    code_name: 'Education Code',
    section: '313',
    url: 'https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=EDC&sectionNum=313.',
    versions,
    source: {
      publisher: 'California Legislative Counsel',
      archive_url: null,
      archive_last_modified: lastModified,
      archive_etag: null
    }
  };
}

const DEC_17 = new Date('2026-12-17T20:00:00Z');

describe('normalizeSection', () => {
  it('accepts the ways people write a section number', () => {
    expect(normalizeSection('44238.5')).toBe('44238.5');
    expect(normalizeSection(' 44238.5. ')).toBe('44238.5');
    expect(normalizeSection('§ 313')).toBe('313');
    expect(normalizeSection('Section 49423.5.1')).toBe('49423.5.1');
    expect(normalizeSection(15278)).toBe('15278');
  });

  it('rejects anything that could name another file', () => {
    for (const bad of ['', '../meta', '313/../../meta', 'index', '313.json', '1.2.3.4', '12a', null, undefined, {}]) {
      expect(normalizeSection(bad)).toBeNull();
    }
  });
});

describe('californiaDate', () => {
  it('uses the date in California, not UTC', () => {
    // 05:00 UTC on January 1 is still December 31 in California.
    expect(californiaDate(new Date('2027-01-01T05:00:00Z'))).toBe('2026-12-31');
    expect(californiaDate(new Date('2027-01-01T09:00:00Z'))).toBe('2027-01-01');
  });
});

describe('longDate', () => {
  it('formats without shifting the day', () => {
    expect(longDate('2027-07-01')).toBe('July 1, 2027');
    expect(longDate('2028-01-01')).toBe('January 1, 2028');
  });
});

describe('versionStatus', () => {
  it('says nothing when no date points away from the version applying', () => {
    expect(versionStatus(version(), '2026-12-17')).toEqual([]);
    expect(versionStatus(version({ effective_date: null }), '2026-12-17')).toEqual([]);
  });

  it('flags text that has not taken effect', () => {
    const v = version({ effective_date: '2027-01-01' });
    expect(versionStatus(v, '2026-12-31')).toEqual(['NOT YET IN EFFECT: takes effect January 1, 2027.']);
    // On the day itself it is in effect.
    expect(versionStatus(v, '2027-01-01')).toEqual([]);
  });

  it('flags a later-operative version until its date', () => {
    const v = version({ operative_date: '2027-07-01' });
    expect(versionStatus(v, '2027-06-30')).toEqual(['NOT YET OPERATIVE: becomes operative July 1, 2027.']);
    expect(versionStatus(v, '2027-07-01')).toEqual([]);
  });

  it('reports a sunset before and after it happens', () => {
    const v = version({ inoperative_date: '2027-07-01', repeal_date: '2028-01-01' });
    expect(versionStatus(v, '2026-12-17')).toEqual([
      'Becomes inoperative July 1, 2027.',
      'Scheduled for repeal January 1, 2028.'
    ]);
    expect(versionStatus(v, '2027-07-01')).toEqual([
      'INOPERATIVE since July 1, 2027.',
      'Scheduled for repeal January 1, 2028.'
    ]);
    expect(versionStatus(v, '2028-01-01')).toEqual([
      'INOPERATIVE since July 1, 2027.',
      'REPEALED as of January 1, 2028.'
    ]);
  });

  it('points at the history note when it says more than the dates', () => {
    expect(versionStatus(version({ read_history: true }), '2026-12-17')).toEqual([
      'Its history note says more about when or whether it applies than these dates show. ' +
        'Read the note.'
    ]);
  });

  it('points at the text when the text speaks about its own timing', () => {
    expect(versionStatus(version({ read_text: true }), '2026-12-17')).toEqual([
      'Its own text appears to set terms for when it starts, stops or is repealed. Read ' +
        'the text for those terms.'
    ]);
  });
});

describe('formatSection', () => {
  it('shows one version with its history, location, text and source', () => {
    const text = formatSection(file([version()]), DEC_17);
    expect(text).toContain('California Education Code section 313');
    expect(text).toContain('History: Amended by Stats. 2019, Ch. 1, Sec. 1.');
    expect(text).toContain('Location: TITLE 1. GENERAL > CHAPTER 3. English Learners');
    expect(text).toContain('\nThe rule.\n');
    expect(text).toContain('archive last rebuilt Mon, 14 Dec 2026 05:22:27 GMT');
    expect(text).toContain('Official page: https://leginfo.legislature.ca.gov/');
    expect(text).not.toContain('Version 1 of');
    expect(text).not.toContain('Status as of');
    expect(text).not.toContain('WARNING');
  });

  it('shows every version and never drops one', () => {
    const text = formatSection(
      file([
        version({ id: 'a', text: 'Old rule.', inoperative_date: '2027-07-01', repeal_date: '2028-01-01' }),
        version({ id: 'b', text: 'New rule.', operative_date: '2027-07-01' })
      ]),
      DEC_17
    );
    expect(text).toContain('publishes 2 versions of this section number');
    expect(text).toContain('=== Version 1 of 2 ===');
    expect(text).toContain('=== Version 2 of 2 ===');
    expect(text).toContain('Old rule.');
    expect(text).toContain('New rule.');
    expect(text).toContain('Status as of 2026-12-17: Becomes inoperative July 1, 2027. Scheduled for repeal January 1, 2028.');
    expect(text).toContain('Status as of 2026-12-17: NOT YET OPERATIVE: becomes operative July 1, 2027.');
    expect(text.indexOf('Old rule.')).toBeLessThan(text.indexOf('New rule.'));
  });

  it('says so when nothing published is in effect yet', () => {
    const pending = [version({ effective_date: '2027-01-01' }), version({ effective_date: '2027-01-01', operative_date: '2029-01-01' })];
    expect(formatSection(file(pending), DEC_17)).toContain('No version published here is in effect yet.');
    // Once the date arrives, or when one version is already in effect, the note goes away.
    expect(formatSection(file(pending), new Date('2027-01-02T20:00:00Z'))).not.toContain('No version published here');
    expect(formatSection(file([version(), pending[0]]), DEC_17)).not.toContain('No version published here');
    expect(formatSection(file([version({ effective_date: null })]), DEC_17)).not.toContain('No version published here');
  });

  it('warns when the copy is old or its age is unknown', () => {
    const old = new Date(Date.parse('Mon, 14 Dec 2026 05:22:27 GMT') + (STALE_AFTER_DAYS + 2) * 86_400_000);
    expect(formatSection(file([version()]), old)).toContain(`WARNING: this copy is ${STALE_AFTER_DAYS + 2} days old`);
    expect(formatSection(file([version()], null), DEC_17)).toContain('WARNING: the age of this copy is unknown');
  });
});
