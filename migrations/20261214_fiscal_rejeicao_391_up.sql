-- Homologacao fiscal: preserva protecoes existentes e exige reconciliacao 391.
CREATE OR REPLACE FUNCTION public.fiscal_proteger_emissao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'Emissao fiscal nao pode ser excluida';
 END IF;
 IF TG_OP = 'INSERT' THEN
  IF NEW.status <> 'INCONCLUSIVA' OR NEW.protocolo IS NOT NULL OR NEW.xml_autorizado IS NOT NULL
     OR NOT EXISTS (SELECT 1 FROM fiscal_documentos d
        WHERE d.id = NEW.documento_id AND d.empresa_id = NEW.empresa_id
        AND d.pedido_id = NEW.pedido_id AND d.ambiente = NEW.ambiente AND d.status = 'ASSINADO') THEN
   RAISE EXCEPTION 'Emissao deve iniciar inconclusiva e vinculada a documento assinado';
  END IF;
 ELSE
  IF (NEW.empresa_id, NEW.documento_id, NEW.pedido_id, NEW.ambiente)
     IS DISTINCT FROM (OLD.empresa_id, OLD.documento_id, OLD.pedido_id, OLD.ambiente)
     OR OLD.status <> 'INCONCLUSIVA' THEN
   RAISE EXCEPTION 'Identidade e resultado fiscal definitivo sao imutaveis';
  END IF;
 END IF;
 IF NEW.status = 'AUTORIZADA' AND
    (NEW.codigo_sefaz IS DISTINCT FROM '100' OR NEW.protocolo IS NULL
     OR NEW.xml_autorizado IS NULL OR NEW.resposta_xml IS NULL) THEN
  RAISE EXCEPTION 'Autorizacao exige codigo, protocolo e XMLs';
 END IF;
 IF NEW.status = 'REJEITADA' AND
    (NEW.codigo_sefaz IS NULL OR NEW.codigo_sefaz NOT IN ('297','301','302','391')
     OR NEW.resposta_xml IS NULL) THEN
  RAISE EXCEPTION 'Rejeicao exige retorno comprovado da SEFAZ';
 END IF;
 -- 391: somente reconciliacao auditada de uma emissao ja rejeitada pela SEFAZ.
 IF NEW.status = 'REJEITADA' AND NEW.codigo_sefaz = '391' THEN
  IF TG_OP <> 'UPDATE' OR OLD.status <> 'INCONCLUSIVA'
     OR OLD.codigo_sefaz IS DISTINCT FROM '391'
     OR NEW.ambiente <> 'HOMOLOGACAO'
     OR OLD.protocolo IS NOT NULL OR NEW.protocolo IS NOT NULL
     OR OLD.xml_autorizado IS NOT NULL OR NEW.xml_autorizado IS NOT NULL
     OR OLD.resposta_xml IS NULL
     OR NEW.resposta_xml IS DISTINCT FROM OLD.resposta_xml
     OR NEW.motivo_sefaz IS DISTINCT FROM OLD.motivo_sefaz
     OR NOT EXISTS (
       SELECT 1 FROM public.fiscal_eventos e
       WHERE e.empresa_id = NEW.empresa_id AND e.documento_id = NEW.documento_id
         AND e.acao = 'REJEICAO_391_CONFIRMADA'
         AND e.detalhes->>'codigo' = '391'
         AND e.detalhes->>'consulta_codigo' = '217'
         AND e.detalhes->>'retorno_sha256' = encode(sha256(OLD.resposta_xml), 'hex')
         AND e.detalhes->>'consulta_sha256' ~ '^[0-9a-f]{64}$'
     ) THEN
   RAISE EXCEPTION 'Rejeicao 391 exige reconciliacao auditada e retorno original preservado';
  END IF;
 END IF;
 RETURN NEW;
END;
$$;
