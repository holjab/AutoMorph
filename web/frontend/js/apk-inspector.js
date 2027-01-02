/**
 * Zero-dependency client-side APK / XAPK inspector.
 * Peeks into ZIP Central Directory + Android Binary XML (AXML) or XAPK manifest.json
 * using Blob.slice() and native DecompressionStream('deflate-raw').
 */
(function (global) {
  'use strict';

  const SIG_EOCD = 0x06054b50;
  const SIG_ZIP64_LOCATOR = 0x07064b50;
  const SIG_ZIP64_EOCD = 0x06064b50;
  const SIG_CD_HEADER = 0x02014b50;
  const SIG_LOCAL_HEADER = 0x04034b50;

  const CHUNK_XML_TREE = 0x0003;
  const CHUNK_STRING_POOL = 0x0001;
  const CHUNK_RESOURCE_MAP = 0x0180;
  const CHUNK_START_ELEMENT = 0x0102;

  const RES_ID_VERSION_CODE = 0x0101021b;
  const RES_ID_VERSION_NAME = 0x0101021c;

  const TYPE_STRING = 0x03;
  const TYPE_INT_DEC = 0x10;
  const TYPE_INT_HEX = 0x11;

  const KNOWN_ABIS = ['arm64-v8a', 'armeabi-v7a', 'x86_64', 'x86'];
  const SPLIT_ABI_MAP = {
    arm64_v8a: 'arm64-v8a',
    'arm64-v8a': 'arm64-v8a',
    armeabi_v7a: 'armeabi-v7a',
    'armeabi-v7a': 'armeabi-v7a',
    x86_64: 'x86_64',
    x86: 'x86',
  };

  const utf8Decoder = new TextDecoder('utf-8');
  const utf16Decoder = new TextDecoder('utf-16le');

  function readUint64AsNumber(dv, offset) {
    const low = dv.getUint32(offset, true);
    const high = dv.getUint32(offset + 4, true);
    return high * 0x100000000 + low;
  }

  function normaliseAbi(raw) {
    if (!raw) return null;
    const key = String(raw).trim().toLowerCase();
    return SPLIT_ABI_MAP[key] || (KNOWN_ABIS.includes(key) ? key : null);
  }

  async function sliceBuffer(file, start, end) {
    return file.slice(start, end).arrayBuffer();
  }

  async function findCentralDirectory(file, baseOffset, totalSize) {
    const tailSize = Math.min(totalSize, 65557);
    if (tailSize < 22) {
      throw new Error('Archive too small to be a valid ZIP.');
    }
    const tailStart = baseOffset + totalSize - tailSize;
    const tailBuf = await sliceBuffer(file, tailStart, baseOffset + totalSize);
    const dv = new DataView(tailBuf);

    let eocdPos = -1;
    for (let i = tailSize - 22; i >= 0; i--) {
      if (dv.getUint32(i, true) === SIG_EOCD) {
        const commentLen = dv.getUint16(i + 20, true);
        if (i + 22 + commentLen === tailSize) {
          eocdPos = i;
          break;
        }
      }
    }
    if (eocdPos < 0) {
      throw new Error('ZIP End-of-Central-Directory record not found.');
    }

    let cdSize = dv.getUint32(eocdPos + 12, true);
    let cdOffset = dv.getUint32(eocdPos + 16, true);
    const totalEntries = dv.getUint16(eocdPos + 10, true);

    if (cdOffset === 0xffffffff || cdSize === 0xffffffff || totalEntries === 0xffff) {
      const locPos = eocdPos - 20;
      if (locPos >= 0 && dv.getUint32(locPos, true) === SIG_ZIP64_LOCATOR) {
        const zip64EocdRel = readUint64AsNumber(dv, locPos + 8);
        const zBuf = await sliceBuffer(file, baseOffset + zip64EocdRel, baseOffset + zip64EocdRel + 56);
        const zdv = new DataView(zBuf);
        if (zdv.getUint32(0, true) === SIG_ZIP64_EOCD) {
          cdSize = readUint64AsNumber(zdv, 40);
          cdOffset = readUint64AsNumber(zdv, 48);
        }
      }
    }

    if (cdOffset + cdSize > totalSize) {
      throw new Error('ZIP Central Directory extends past end of archive.');
    }

    return { cdOffset, cdSize };
  }

  async function parseZipDirectory(file, baseOffset, totalSize) {
    const { cdOffset, cdSize } = await findCentralDirectory(file, baseOffset, totalSize);
    const cdBuf = await sliceBuffer(file, baseOffset + cdOffset, baseOffset + cdOffset + cdSize);
    const dv = new DataView(cdBuf);
    const bytes = new Uint8Array(cdBuf);

    const entries = [];
    const byName = new Map();
    let pos = 0;

    while (pos + 46 <= cdBuf.byteLength) {
      if (dv.getUint32(pos, true) !== SIG_CD_HEADER) break;

      const method = dv.getUint16(pos + 10, true);
      let compSize = dv.getUint32(pos + 20, true);
      let uncompSize = dv.getUint32(pos + 24, true);
      const nameLen = dv.getUint16(pos + 28, true);
      const extraLen = dv.getUint16(pos + 30, true);
      const commentLen = dv.getUint16(pos + 32, true);
      let localOffset = dv.getUint32(pos + 42, true);

      const nameStart = pos + 46;
      const nameEnd = nameStart + nameLen;
      if (nameEnd + extraLen + commentLen > cdBuf.byteLength) break;

      const name = utf8Decoder.decode(bytes.subarray(nameStart, nameEnd));

      if (extraLen > 0 && (uncompSize === 0xffffffff || compSize === 0xffffffff || localOffset === 0xffffffff)) {
        let ep = nameEnd;
        const extraEnd = nameEnd + extraLen;
        while (ep + 4 <= extraEnd) {
          const headerId = dv.getUint16(ep, true);
          const dataSize = dv.getUint16(ep + 2, true);
          ep += 4;
          if (headerId === 0x0001 && ep + dataSize <= extraEnd) {
            let zPos = ep;
            if (uncompSize === 0xffffffff && zPos + 8 <= ep + dataSize) {
              uncompSize = readUint64AsNumber(dv, zPos);
              zPos += 8;
            }
            if (compSize === 0xffffffff && zPos + 8 <= ep + dataSize) {
              compSize = readUint64AsNumber(dv, zPos);
              zPos += 8;
            }
            if (localOffset === 0xffffffff && zPos + 8 <= ep + dataSize) {
              localOffset = readUint64AsNumber(dv, zPos);
            }
            break;
          }
          ep += dataSize;
        }
      }

      const entry = { name, method, compSize, uncompSize, localOffset };
      entries.push(entry);
      byName.set(name, entry);
      pos = nameEnd + extraLen + commentLen;
    }

    return { entries, byName };
  }

  async function getEntryPayloadBounds(file, baseOffset, entry) {
    const lhStart = baseOffset + entry.localOffset;
    const lhBuf = await sliceBuffer(file, lhStart, lhStart + 30);
    const dv = new DataView(lhBuf);
    if (dv.getUint32(0, true) !== SIG_LOCAL_HEADER) {
      throw new Error(`Invalid local ZIP header for ${entry.name}`);
    }
    const nameLen = dv.getUint16(26, true);
    const extraLen = dv.getUint16(28, true);
    const payloadOffset = lhStart + 30 + nameLen + extraLen;
    return { payloadOffset, compSize: entry.compSize, uncompSize: entry.uncompSize, method: entry.method };
  }

  async function readZipEntryBytes(file, baseOffset, entry) {
    const { payloadOffset, compSize, method } = await getEntryPayloadBounds(file, baseOffset, entry);
    const rawBuf = await sliceBuffer(file, payloadOffset, payloadOffset + compSize);

    if (method === 0) {
      return new Uint8Array(rawBuf);
    }
    if (method === 8) {
      if (typeof DecompressionStream === 'undefined') {
        throw new Error('Browser lacks DecompressionStream support.');
      }
      const stream = new Blob([rawBuf]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
      const outBuf = await new Response(stream).arrayBuffer();
      return new Uint8Array(outBuf);
    }
    throw new Error(`Unsupported ZIP compression method ${method} for ${entry.name}`);
  }

  function decodeStringPool(bytes, dv, chunkPos, chunkHeaderSize) {
    const stringCount = dv.getUint32(chunkPos + 8, true);
    const flags = dv.getUint32(chunkPos + 16, true);
    const stringsStart = dv.getUint32(chunkPos + 20, true);
    const isUtf8 = (flags & 0x100) !== 0;

    const offsetsBase = chunkPos + chunkHeaderSize;
    const dataBase = chunkPos + stringsStart;
    const strings = new Array(stringCount);

    for (let i = 0; i < stringCount; i++) {
      const relOffset = dv.getUint32(offsetsBase + i * 4, true);
      let p = dataBase + relOffset;
      if (p >= bytes.length) {
        strings[i] = '';
        continue;
      }

      if (isUtf8) {
        // UTF-16 length (1 or 2 bytes) followed by UTF-8 byte length (1 or 2 bytes)
        if ((bytes[p++] & 0x80) !== 0) p++;
        let u8len = bytes[p++];
        if ((u8len & 0x80) !== 0) {
          u8len = ((u8len & 0x7f) << 8) | bytes[p++];
        }
        strings[i] = utf8Decoder.decode(bytes.subarray(p, p + u8len));
      } else {
        let u16len = dv.getUint16(p, true);
        p += 2;
        if ((u16len & 0x8000) !== 0) {
          u16len = ((u16len & 0x7fff) << 16) | dv.getUint16(p, true);
          p += 2;
        }
        strings[i] = utf16Decoder.decode(bytes.subarray(p, p + u16len * 2));
      }
    }
    return strings;
  }

  function parseAndroidManifestBinary(bytes) {
    if (!bytes || bytes.length < 8) {
      throw new Error('AndroidManifest.xml is empty or truncated.');
    }
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const rootType = dv.getUint16(0, true);
    const rootHeaderSize = dv.getUint16(2, true);
    if (rootType !== CHUNK_XML_TREE || rootHeaderSize < 8) {
      throw new Error('Invalid Android Binary XML header.');
    }

    let strings = [];
    let resourceIds = [];
    let pos = rootHeaderSize;

    while (pos + 8 <= bytes.length) {
      const chunkType = dv.getUint16(pos, true);
      const chunkHeaderSize = dv.getUint16(pos + 2, true);
      const chunkSize = dv.getUint32(pos + 4, true);
      if (chunkSize < 8 || pos + chunkSize > bytes.length) break;

      if (chunkType === CHUNK_STRING_POOL) {
        strings = decodeStringPool(bytes, dv, pos, chunkHeaderSize);
      } else if (chunkType === CHUNK_RESOURCE_MAP) {
        const count = Math.floor((chunkSize - chunkHeaderSize) / 4);
        resourceIds = new Array(count);
        for (let i = 0; i < count; i++) {
          resourceIds[i] = dv.getUint32(pos + chunkHeaderSize + i * 4, true);
        }
      } else if (chunkType === CHUNK_START_ELEMENT) {
        const extBase = pos + chunkHeaderSize;
        if (extBase + 14 > bytes.length) break;

        const nameIdx = dv.getInt32(extBase + 4, true);
        const attrStart = dv.getUint16(extBase + 8, true);
        const attrSize = dv.getUint16(extBase + 10, true);
        const attrCount = dv.getUint16(extBase + 12, true);
        const elemName = strings[nameIdx] || '';

        if (elemName === 'manifest') {
          let packageName = null;
          let versionName = null;
          let versionCode = null;
          let splitName = null;

          for (let a = 0; a < attrCount; a++) {
            const ap = extBase + attrStart + a * attrSize;
            if (ap + 20 > pos + chunkSize) break;

            const attrNameIdx = dv.getInt32(ap + 4, true);
            const rawValIdx = dv.getInt32(ap + 8, true);
            const valType = bytes[ap + 15];
            const valData = dv.getInt32(ap + 16, true);

            const resId = attrNameIdx >= 0 && attrNameIdx < resourceIds.length ? resourceIds[attrNameIdx] : 0;
            const attrName = attrNameIdx >= 0 && attrNameIdx < strings.length ? strings[attrNameIdx] : '';

            const readStr = () => {
              if (rawValIdx >= 0 && rawValIdx < strings.length) return strings[rawValIdx];
              if (valType === TYPE_STRING && valData >= 0 && valData < strings.length) return strings[valData];
              return null;
            };

            if (attrName === 'package') {
              packageName = readStr();
            } else if (attrName === 'split') {
              splitName = readStr();
            } else if (resId === RES_ID_VERSION_NAME || attrName === 'versionName') {
              versionName = readStr();
            } else if (resId === RES_ID_VERSION_CODE || attrName === 'versionCode') {
              if (valType === TYPE_INT_DEC || valType === TYPE_INT_HEX) {
                versionCode = valData >>> 0;
              } else if (valType === TYPE_STRING) {
                const parsed = parseInt(readStr() || '', 10);
                if (Number.isFinite(parsed)) versionCode = parsed;
              }
            }
          }

          return { packageName, versionName, versionCode, splitName };
        }
      }

      pos += chunkSize;
    }

    throw new Error('No <manifest> element found in AndroidManifest.xml.');
  }

  function extractAbisFromEntries(entries) {
    const abis = new Set();
    for (const entry of entries) {
      const name = entry.name;
      if (name.startsWith('lib/') && name.endsWith('.so')) {
        const parts = name.split('/');
        if (parts.length >= 3) {
          const abi = normaliseAbi(parts[1]);
          if (abi) abis.add(abi);
        }
      } else if (name.endsWith('.apk')) {
        const m = name.match(/(?:^|\/)(?:split_)?config\.([a-z0-9_-]+)\.apk$/i);
        if (m) {
          const abi = normaliseAbi(m[1]);
          if (abi) abis.add(abi);
        }
      }
    }
    return Array.from(abis);
  }

  async function inspectApkAtRange(file, baseOffset, totalSize) {
    const { entries, byName } = await parseZipDirectory(file, baseOffset, totalSize);
    const manifestEntry = byName.get('AndroidManifest.xml');
    if (!manifestEntry) {
      return { entries, byName, manifest: null };
    }
    const manifestBytes = await readZipEntryBytes(file, baseOffset, manifestEntry);
    const manifest = parseAndroidManifestBinary(manifestBytes);
    const abis = extractAbisFromEntries(entries);
    return { entries, byName, manifest, abis };
  }

  async function inspectPackageFile(file) {
    if (!file) {
      return { ok: false, format: 'unknown', packageName: null, versionName: null, versionCode: null, abis: [], isSplitBundle: false, warnings: [], error: 'No file selected.' };
    }

    try {
      const { entries, byName } = await parseZipDirectory(file, 0, file.size);
      const hasRootManifestXml = byName.has('AndroidManifest.xml');
      const hasXapkManifestJson = byName.has('manifest.json');
      const hasApkmInfoJson = byName.has('info.json');
      const innerApks = entries.filter((e) => e.name.toLowerCase().endsWith('.apk'));

      // 1. Standalone APK (or mislabeled APK with bundle extension)
      if (hasRootManifestXml) {
        const manifestBytes = await readZipEntryBytes(file, 0, byName.get('AndroidManifest.xml'));
        const manifest = parseAndroidManifestBinary(manifestBytes);
        const abis = extractAbisFromEntries(entries);
        const warnings = [];
        const isSplit = Boolean(manifest.splitName);
        if (isSplit) {
          warnings.push(`This appears to be a split APK ("${manifest.splitName}"), not a base APK.`);
        }
        return {
          ok: true,
          format: 'apk',
          packageName: manifest.packageName || null,
          versionName: manifest.versionName || null,
          versionCode: manifest.versionCode ?? null,
          abis,
          isSplitBundle: isSplit,
          warnings,
          error: null,
        };
      }

      // 2. XAPK / APKM / APKS split bundle
      if (hasXapkManifestJson || hasApkmInfoJson || innerApks.length > 0) {
        const lowerName = (file.name || '').toLowerCase();
        const bundleFormat = lowerName.endsWith('.apkm') || (!lowerName.endsWith('.xapk') && !lowerName.endsWith('.apks') && hasApkmInfoJson)
          ? 'apkm'
          : lowerName.endsWith('.apks')
            ? 'apks'
            : 'xapk';

        let packageName = null;
        let versionName = null;
        let versionCode = null;
        const abiSet = new Set(extractAbisFromEntries(entries));
        const warnings = [];

        if (hasXapkManifestJson) {
          try {
            const jsonBytes = await readZipEntryBytes(file, 0, byName.get('manifest.json'));
            const meta = JSON.parse(utf8Decoder.decode(jsonBytes));
            if (meta && typeof meta === 'object') {
              packageName = meta.package_name || null;
              versionName = meta.version_name || null;
              if (meta.version_code !== undefined && meta.version_code !== null) {
                const vc = parseInt(String(meta.version_code), 10);
                if (Number.isFinite(vc)) versionCode = vc;
              }
              if (Array.isArray(meta.split_apks)) {
                for (const sp of meta.split_apks) {
                  const idOrFile = `${sp?.id || ''} ${sp?.file || ''}`;
                  for (const key of Object.keys(SPLIT_ABI_MAP)) {
                    if (idOrFile.toLowerCase().includes(key)) {
                      abiSet.add(SPLIT_ABI_MAP[key]);
                    }
                  }
                }
              }
            }
          } catch (_) {
            warnings.push('Could not parse XAPK manifest.json.');
          }
        }

        // Peek inside uncompressed inner APKs first (exact AndroidManifest.xml versionName)
        const sortedInner = [...innerApks].sort((a, b) => {
          const aBase = a.name.toLowerCase() === 'base.apk' ? 0 : 1;
          const bBase = b.name.toLowerCase() === 'base.apk' ? 0 : 1;
          return aBase - bBase;
        });

        for (const inner of sortedInner) {
          if (inner.method !== 0) continue;
          if (packageName && versionName && abiSet.size > 0) break;

          try {
            const bounds = await getEntryPayloadBounds(file, 0, inner);
            const innerRes = await inspectApkAtRange(file, bounds.payloadOffset, bounds.uncompSize);
            if (innerRes.abis) {
              for (const abi of innerRes.abis) abiSet.add(abi);
            }
            if (innerRes.manifest && !innerRes.manifest.splitName) {
              if (!packageName && innerRes.manifest.packageName) packageName = innerRes.manifest.packageName;
              if (!versionName && innerRes.manifest.versionName) versionName = innerRes.manifest.versionName;
              if (versionCode === null && innerRes.manifest.versionCode !== null) versionCode = innerRes.manifest.versionCode;
            }
          } catch (_) {
            // Continue checking remaining stored inner APKs
          }
        }

        // Fallback to APKMirror info.json if base.apk was compressed or missing metadata
        if (hasApkmInfoJson) {
          try {
            const infoBytes = await readZipEntryBytes(file, 0, byName.get('info.json'));
            const info = JSON.parse(utf8Decoder.decode(infoBytes));
            if (info && typeof info === 'object') {
              if (!packageName) packageName = info.pname || info.package_name || null;
              if (!versionName) versionName = info.release_version || info.version_name || info.version || null;
              if (versionCode === null) {
                const rawVc = info.versioncode ?? info.version_code;
                if (rawVc !== undefined && rawVc !== null) {
                  const vc = parseInt(String(rawVc), 10);
                  if (Number.isFinite(vc)) versionCode = vc;
                }
              }
              if (Array.isArray(info.arches)) {
                for (const rawAbi of info.arches) {
                  const abi = normaliseAbi(rawAbi);
                  if (abi) abiSet.add(abi);
                }
              }
            }
          } catch (_) {
            warnings.push('Could not parse APKM info.json.');
          }
        }

        if (!packageName && !versionName) {
          return {
            ok: false,
            format: bundleFormat,
            packageName: null,
            versionName: null,
            versionCode: null,
            abis: Array.from(abiSet),
            isSplitBundle: true,
            warnings,
            error: 'Bundle has no readable manifest metadata and inner APKs are compressed; server will inspect after upload.',
          };
        }

        return {
          ok: true,
          format: bundleFormat,
          packageName,
          versionName,
          versionCode,
          abis: Array.from(abiSet),
          isSplitBundle: true,
          warnings,
          error: null,
        };
      }

      return {
        ok: false,
        format: 'unknown',
        packageName: null,
        versionName: null,
        versionCode: null,
        abis: [],
        isSplitBundle: false,
        warnings: [],
        error: 'No AndroidManifest.xml or inner .apk files found.',
      };
    } catch (err) {
      return {
        ok: false,
        format: 'unknown',
        packageName: null,
        versionName: null,
        versionCode: null,
        abis: [],
        isSplitBundle: false,
        warnings: [],
        error: err && err.message ? err.message : 'Unable to inspect archive locally.',
      };
    }
  }

  global.inspectPackageFile = inspectPackageFile;
})(window);
