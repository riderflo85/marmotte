import { useState } from "react";

import { postJoin } from "../../api/generated";
import { refusalText } from "../../api/refusals.ts";
import { cleanDeviceName } from "../../device/identity.ts";
import { isLongEnough, pairingRequest } from "../../state/enterNest.ts";
import { EntryForm, type EntryFormProps } from "./EntryForm.tsx";
import { CodeField, NameField, SecretField } from "./fields.tsx";

/** « Rejoindre le nid » : with the name of the nest, its security code and an invitation of a device of the nest. */
export function JoinNestForm({ deviceName, onDeviceName, onPaired, onBusy, onRefused }: EntryFormProps) {
  const [nestName, setNestName] = useState("");
  const [securityCode, setSecurityCode] = useState("");
  const [invitationCode, setInvitationCode] = useState("");
  const names = [nestName, deviceName].map(cleanDeviceName);

  const send = async () => {
    const [nest_name, device_name] = names;
    const body = { nest_name, security_code: securityCode, invitation_code: invitationCode, device_name };
    return (await postJoin({ body, ...pairingRequest() })).data;
  };

  return (
    <EntryForm
      submitLabel="Rejoindre"
      complete={!names.includes("") && isLongEnough(securityCode) && invitationCode.trim() !== ""}
      send={send}
      onPaired={onPaired}
      onBusy={onBusy}
      onRefused={onRefused}
      refused={refusalText("pairing_refused")}
      unconfirmed="l'invitation est peut-être utilisée. Demandes-en une nouvelle, puis retire l'appareil en trop, s'il y en a un."
    >
      <NameField label="Nom du nid" value={nestName} onChange={setNestName} />
      <SecretField label="Code de sécurité" value={securityCode} onChange={setSecurityCode} />
      <CodeField
        label="Code d'invitation"
        value={invitationCode}
        onChange={setInvitationCode}
        hint="Une invitation dure 5 minutes : s'il est trop tard, demandes-en une nouvelle."
      />
      <NameField label="Nom de l'appareil" value={deviceName} onChange={onDeviceName} />
    </EntryForm>
  );
}
