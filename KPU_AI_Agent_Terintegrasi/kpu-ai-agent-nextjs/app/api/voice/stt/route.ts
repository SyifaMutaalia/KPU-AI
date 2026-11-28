import { NextRequest, NextResponse } from 'next/server';
import { callFastAPIBinary, checkRequestOrigin } from '@/lib/backend';
export const runtime = 'nodejs';
export const maxDuration = 60;
const MAX_BYTES = 3_000_000;
export async function POST(request: NextRequest) {
  const denied = checkRequestOrigin(request); if (denied) return denied;
  const type = (request.headers.get('content-type') || '').toLowerCase();
  if (!type.startsWith('audio/')) return NextResponse.json({ error: 'Format rekaman tidak didukung.' }, { status: 415 });
  const audio = await request.arrayBuffer();
  if (!audio.byteLength) return NextResponse.json({ error: 'Rekaman kosong.' }, { status: 400 });
  if (audio.byteLength > MAX_BYTES) return NextResponse.json({ error: 'Rekaman terlalu panjang. Maksimal sekitar 1 menit.' }, { status: 413 });
  return callFastAPIBinary(request, '/api/v1/voice/stt', audio, type);
}
