import { useState } from "react";

import { postRecover } from "../../api/generated";
import { cleanDeviceName } from "../../device/identity.ts";
import { isLongEnough, pairingRequest } from "../../state/enterNest.ts";
import { StepTitle } from "../StepTitle.tsx";
import styles from "../WelcomeFlow.module.css";
import { EntryForm, type EntryFormProps } from "./EntryForm.tsx";
import { CodeField, NameField, SecretField } from "./fields.tsx";

/** The return of the super admin who has no device left: the code of the label and the security code. */
export function RecoverForm(props: EntryFormProps & { onBack: () => void; backDisabled?: boolean }) {
  const { deviceName, onDeviceName, onPaired, onBusy, onRefused, onBack, backDisabled } = props;
  const [labelCode, setLabelCode] = useState("");
  const [securityCode, setSecurityCode] = useState("");
  const name = cleanDeviceName(deviceName);

  const send = async () => {
    const body = { label_code: labelCode, security_code: securityCode, device_name: name };
    return (await postRecover({ body, ...pairingRequest() })).data;
  };

  return (
    <>
      <StepTitle>Revenir comme super admin</StepTitle>
      <EntryForm
        submitLabel="Revenir dans le nid"
        complete={labelCode.trim() !== "" && isLongEnough(securityCode) && name !== ""}
        send={send}
        onPaired={onPaired}
        onBusy={onBusy}
        onRefused={onRefused}
        refused="Le code de l'étiquette ou le code de sécurité ne convient pas."
        unconfirmed="tu peux réessayer, puis vérifier la liste des appareils : il peut y en avoir un en trop, ou un ancien remplacé."
      >
        <CodeField label="Code de l'étiquette" value={labelCode} onChange={setLabelCode} />
        <SecretField label="Code de sécurité" value={securityCode} onChange={setSecurityCode} />
        <NameField label="Nom de l'appareil" value={deviceName} onChange={onDeviceName} />
      </EntryForm>
      <button type="button" className={styles.link} disabled={backDisabled} onClick={onBack}>
        Retour
      </button>
    </>
  );
}
