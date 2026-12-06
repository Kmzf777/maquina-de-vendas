import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { converterParaOggVoz, type OpcoesConversao } from './converter-audio';
import { validarOggOpus } from './ogg-opus';
import { describeOutboundMediaContent } from '@/lib/media-message-content';
import { isLeadBlocked, MENSAGEM_LEAD_BLOQUEADO } from "@/lib/supabase/lead-blocked";
import { resolveSendTarget, LEAD_SEND_FIELDS, type SendTargetLead } from "@/lib/whatsapp/send-target";

const META_API_VERSION = "v21.0";
const MAX_SIZE_MEDIA = 16 * 1024 * 1024;   // 16MB — áudio e imagem
const MAX_SIZE_DOCUMENT = 100 * 1024 * 1024; // 100MB — documentos

const META_SUPPORTED_AUDIO_TYPES = new Set([
  'audio/aac',
  'audio/mp4',
  'audio/mpeg',
  'audio/amr',
  'audio/ogg',
  'audio/opus',
]);

// Mensagem de voz do WhatsApp: a Meta só mostra o botão de tocar até 512 KB; acima
// disso o cliente vê o ícone de baixar. A 32 kbps cabem ~2 min; a 16 kbps, ~4 min.
const LIMITE_ICONE_VOZ = 512 * 1024;
const KBPS_VOZ = 32;
const KBPS_VOZ_LONGA = 16;
const MENSAGEM_AUDIO_INVALIDO =
  'O áudio não foi enviado: não foi possível preparar a gravação para o WhatsApp. Grave de novo.';

/** OGG/Opus mono que passa no validador: é o que o WhatsApp do cliente consegue tocar. */
function ehVozValida(ogg: Uint8Array): boolean {
  const r = validarOggOpus(ogg);
  if (!r.valido) console.warn(`[send-media] OGG inválido (${r.motivo}): ${r.detalhe}`);
  else if (r.canais !== 1) console.warn(`[send-media] OGG com ${r.canais} canais; voz exige mono`);
  return r.valido && r.canais === 1;
}

async function tentarConverter(entrada: Buffer, mime: string, opcoes: OpcoesConversao): Promise<Buffer | null> {
  try {
    const saida = await converterParaOggVoz(entrada, mime, opcoes);
    return ehVozValida(saida) ? saida : null;
  } catch {
    return null; // o conversor já registrou o erro do ffmpeg
  }
}

/**
 * Converte para mensagem de voz e SÓ devolve arquivo que passa no validador.
 * Inválido: reconverte uma vez de outro jeito (via WAV). Continua inválido: `null`,
 * e a rota não envia nada (melhor o vendedor gravar de novo do que o cliente receber
 * um áudio que não toca). Acima de 512 KB: tenta uma versão mais leve.
 */
async function prepararVoz(entrada: Buffer, mime: string): Promise<Buffer | null> {
  let modo: OpcoesConversao['modo'] = 'direto';
  let voz = await tentarConverter(entrada, mime, { modo, kbps: KBPS_VOZ });
  if (!voz) {
    modo = 'via-wav';
    voz = await tentarConverter(entrada, mime, { modo, kbps: KBPS_VOZ });
  }
  if (!voz) return null;
  if (voz.length > LIMITE_ICONE_VOZ) {
    const leve = await tentarConverter(entrada, mime, { modo, kbps: KBPS_VOZ_LONGA });
    if (leve && leve.length < voz.length) voz = leve;
    if (voz.length > LIMITE_ICONE_VOZ) {
      console.warn(`[send-media] voz com ${voz.length} bytes (> 512 KB): o cliente verá o ícone de baixar`);
    }
  }
  return voz;
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id: conversationId } = await params;

  const supabase = await getServiceSupabase();

  let formData: FormData;
  try {
    formData = await request.formData();
  } catch {
    return NextResponse.json({ error: "Invalid form data" }, { status: 400 });
  }

  const file = formData.get("file") as File | null;
  if (!file) {
    return NextResponse.json({ error: "file is required" }, { status: 400 });
  }

  const originalFilename = ((formData.get("filename") as string | null) ?? file.name ?? "documento").slice(0, 255);

  if (file.size === 0) {
    return NextResponse.json({ error: "Arquivo vazio" }, { status: 400 });
  }

  const mimeType = file.type;
  let messageType: "audio" | "image" | "document";
  if (mimeType.startsWith("audio/")) {
    messageType = "audio";
  } else if (mimeType.startsWith("image/")) {
    messageType = "image";
  } else {
    messageType = "document";
  }

  const maxSize = messageType === "document" ? MAX_SIZE_DOCUMENT : MAX_SIZE_MEDIA;
  if (file.size > maxSize) {
    const limitLabel = messageType === "document" ? "100MB" : "16MB";
    return NextResponse.json(
      { error: `Arquivo muito grande (máx ${limitLabel})` },
      { status: 400 }
    );
  }

  const { data: conv, error: convError } = await supabase
    .from("conversations")
    .select(`*, leads(id, ${LEAD_SEND_FIELDS}, opt_out), channels(id, provider, provider_config)`)
    .eq("id", conversationId)
    .single();

  if (convError || !conv) {
    return NextResponse.json({ error: "Conversation not found" }, { status: 404 });
  }

  const channel = conv.channels as {
    id: string;
    provider: string;
    provider_config: Record<string, string>;
  } | null;
  const lead = conv.leads as ({ id: string; opt_out?: boolean | null } & SendTargetLead) | null;

  // Endereço ENTREGÁVEL (wa_id real quando houver) — ver lib/whatsapp/send-target.ts.
  const target = resolveSendTarget(lead);
  if (!channel || !lead || !target) {
    return NextResponse.json({ error: "Invalid conversation data" }, { status: 400 });
  }

  // BLOQUEIO: mesmo motivo do send/route.ts — envio manual do operador também é barrado,
  // e esta rota fala direto com a graph.facebook.com. Guard aqui em cima, e não junto do
  // POST de /messages: assim nem a conversão de áudio (ffmpeg) nem o upload para a Media
  // API da Meta chegam a rodar para um lead bloqueado.
  if (await isLeadBlocked(supabase, lead.id, lead.opt_out)) {
    return NextResponse.json({ error: MENSAGEM_LEAD_BLOQUEADO }, { status: 403 });
  }

  if (channel.provider !== "meta_cloud") {
    return NextResponse.json(
      { error: "Envio de mídia disponível apenas para Meta Cloud" },
      { status: 400 }
    );
  }

  const { phone_number_id, access_token, api_version } = channel.provider_config;
  const version = api_version || META_API_VERSION;

  if (!phone_number_id || !access_token) {
    console.error("[send-media] channel misconfigured — missing phone_number_id or access_token");
    return NextResponse.json({ error: "Canal não configurado corretamente" }, { status: 500 });
  }

  try {
    // Áudio gravado no CRM (WebM do Chrome) vira mensagem de voz: OGG/Opus mono,
    // conferido pelo validador antes de sair. OGG que já chega pronto também é conferido.
    // Os outros formatos que a Meta aceita (mp3, aac, m4a, amr) seguem como áudio comum.
    let uploadBlob: Blob = file;
    let uploadMime = mimeType;
    let uploadFilename = originalFilename || file.name || 'arquivo';
    let enviarComoVoz = false;
    if (messageType === 'audio') {
      const baseMime = mimeType.split(';')[0].trim();
      const jaEhOgg = baseMime === 'audio/ogg' || baseMime === 'audio/opus';
      if (jaEhOgg || !META_SUPPORTED_AUDIO_TYPES.has(baseMime)) {
        const entrada = Buffer.from(await file.arrayBuffer());
        const voz = jaEhOgg && ehVozValida(entrada) ? entrada : await prepararVoz(entrada, mimeType);
        if (!voz) {
          console.error(`[send-media] áudio bloqueado: ${mimeType}, ${entrada.length} bytes, conversa ${conversationId}`);
          return NextResponse.json({ error: MENSAGEM_AUDIO_INVALIDO }, { status: 422 });
        }
        uploadBlob = new Blob([new Uint8Array(voz)], { type: 'audio/ogg' });
        uploadMime = 'audio/ogg';
        uploadFilename = 'audio.ogg';
        enviarComoVoz = true;
      }
    }

    // Step 1: Upload to Meta Media API
    const uploadForm = new FormData();
    uploadForm.append("file", uploadBlob, uploadFilename);
    uploadForm.append("messaging_product", "whatsapp");
    uploadForm.append("type", uploadMime);

    const uploadResp = await fetch(
      `https://graph.facebook.com/${version}/${phone_number_id}/media`,
      {
        method: "POST",
        headers: { Authorization: `Bearer ${access_token}` },
        body: uploadForm,
      }
    );

    if (!uploadResp.ok) {
      const err = await uploadResp.text();
      console.error("[send-media] Meta upload failed:", err);
      return NextResponse.json(
        { error: "Falha ao enviar arquivo para WhatsApp" },
        { status: 502 }
      );
    }

    const { id: mediaId } = (await uploadResp.json()) as { id: string };

    // Step 2: Send message via Meta Graph API
    const mediaBody =
      messageType === "document"
        ? { id: mediaId, filename: originalFilename }
        : enviarComoVoz
        ? { id: mediaId, voice: true }
        : { id: mediaId };

    const sendPayload = {
      messaging_product: "whatsapp",
      to: target,
      type: messageType,
      [messageType]: mediaBody,
    };

    const sendResp = await fetch(
      `https://graph.facebook.com/${version}/${phone_number_id}/messages`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${access_token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(sendPayload),
      }
    );

    if (!sendResp.ok) {
      const err = await sendResp.text();
      console.error("[send-media] Meta send failed:", err);
      return NextResponse.json(
        { error: "Falha ao enviar mensagem" },
        { status: 502 }
      );
    }

    // wamid da resposta da Meta — paridade com send/route.ts (sendViaMeta). Sem isso,
    // o histórico ficava sem wamid p/ mensagens de mídia (auditoria 10/07). Tolera
    // ausência do campo: envio já foi aceito pela Meta, não falha o request por isto.
    let sentWamid: string | null = null;
    try {
      const sendJson = (await sendResp.json()) as { messages?: { id?: string }[] };
      sentWamid = sendJson?.messages?.[0]?.id ?? null;
    } catch (parseErr) {
      console.warn("[send-media] failed to parse Meta send response JSON:", parseErr);
    }

    // Step 3: Upload a copy to Supabase Storage for permanent playback URL
    let storageUrl: string | null = null;
    try {
      const uploadBytes = Buffer.from(await uploadBlob.arrayBuffer());
      const storagePath = `outbound/${Date.now()}_${uploadFilename}`;
      const { error: storageError } = await supabase.storage
        .from("whatsapp-media")
        .upload(storagePath, uploadBytes, {
          contentType: uploadMime,
          upsert: false,
        });
      if (!storageError) {
        const { data: urlData } = supabase.storage
          .from("whatsapp-media")
          .getPublicUrl(storagePath);
        storageUrl = urlData?.publicUrl ?? null;
      } else {
        console.warn("[send-media] supabase storage upload failed:", storageError.message);
      }
    } catch (storageErr) {
      console.warn("[send-media] supabase storage upload error:", storageErr);
    }

    // Step 4: Save to DB
    const insertData: Record<string, unknown> = {
      lead_id: lead.id,
      conversation_id: conversationId,
      role: "assistant",
      content: describeOutboundMediaContent(messageType, originalFilename),
      sent_by: "seller",
      message_type: messageType,
      media_url: storageUrl ?? mediaId,
    };
    if (sentWamid) {
      insertData.wamid = sentWamid;
      // "accepted" = aceito pela fila da Meta (HTTP 200 + wamid), NÃO entregue — mesma
      // semântica de send/route.ts. O webhook de status promove p/ sent/delivered/read.
      insertData.delivery_status = "accepted";
    }
    await supabase.from("messages").insert(insertData);

    await supabase
      .from("conversations")
      .update({
        unread_count: 0,
        last_msg_at: new Date().toISOString(),
      })
      .eq("id", conversationId);

    return NextResponse.json({ status: "sent" });
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : "Failed to send media";
    console.error('[send-media] unhandled error:', msg);
    return NextResponse.json({ error: msg }, { status: 500 });
  }
}
