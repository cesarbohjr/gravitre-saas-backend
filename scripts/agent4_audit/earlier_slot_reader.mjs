import {lstat, realpath} from 'node:fs/promises';
import {join} from 'node:path';
import {retrieveScheduledReport} from './scheduled_report.mjs';

// The caller supplies its existing trusted report directory at construction.
// Requests accept only a slot and digest. No launcher enables this reader.
export function createEarlierSlotReader({directory, enabled = false}) {
  return async function verify(slotText, reportId) {
    if (enabled !== true || typeof slotText !== 'string' || typeof reportId !== 'string' ||
        !/^[1-9][0-9]{0,14}$/.test(slotText) || !/^[a-f0-9]{64}$/.test(reportId)) return false;
    const slot = Number(slotText);
    if (slot % 600000 !== 0 || slot >= Math.floor(Date.now() / 600000) * 600000) return false;
    try {
      if (await realpath(directory) !== directory) return false;
      const owner = process.geteuid();
      const dir = await lstat(directory);
      if (!dir.isDirectory() || dir.uid !== owner || (dir.mode & 0o077) !== 0) return false;
      const file = await lstat(join(directory, 'slot-' + slot + '.json'));
      if (!file.isFile() || file.uid !== owner || (file.mode & 0o377) !== 0) return false;
      return Boolean(await retrieveScheduledReport({directory, slot, reportId}));
    } catch {
      return false;
    }
  };
}
