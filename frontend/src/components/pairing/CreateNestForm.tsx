import { useState } from "react";

import { postNest } from "../../api/generated";
import { cleanDeviceName } from "../../device/identity.ts";
import { isLongEnough, pairingRequest } from "../../state/enterNest.ts";
import { StepTitle } from "../StepTitle.tsx";
import { EntryForm, type EntryFormProps } from "./EntryForm.tsx";
import { CodeField, NameField, SecretField } from "./fields.tsx";

type CreateNestFormProps = EntryFormProps & {
  /** Somebody else created the nest meanwhile: there is nothing left but to join it. */
  onNestExists: () => void;
};

/** « Créer le nid » : with the code of the label, the first device becomes the one of the super admin. */
export function CreateNestForm({ deviceName, onDeviceName, onPaired, onBusy, onNestExists }: CreateNestFormProps) {
  const [labelCode, setLabelCode] = useState("");
  const [nestName, setNestName] = useState("");
  const [securityCode, setSecurityCode] = useState("");
  const [again, setAgain] = useState("");
  const [personName, setPersonName] = useState("");
  const names = [nestName, personName, deviceName].map(cleanDeviceName);

  const send = async () => {
    const [nest_name, person_name, device_name] = names;
    const body = { label_code: labelCode, nest_name, security_code: securityCode, person_name, device_name };
    return (await postNest({ body, ...pairingRequest() })).data;
  };

  return (
    <>
      <StepTitle>Créer le nid</StepTitle>
      <p>Le nid réunit les appareils de la famille. Le code de l'étiquette est collé sur le babyphone.</p>
      <EntryForm
        submitLabel="Créer"
        complete={labelCode.trim() !== "" && !names.includes("") && isLongEnough(securityCode) && again !== ""}
        invalid={again === securityCode ? null : "Les deux codes de sécurité ne sont pas pareils."}
        send={send}
        onPaired={onPaired}
        onBusy={onBusy}
        refused="Le code de l'étiquette ne convient pas."
        unconfirmed="si le nouvel essai dit que le nid existe, reviens avec « Je suis le super admin et je n'ai plus d'appareil »."
        onRefusal={(code) => {
          if (code !== "nest_exists") {
            return false;
          }
          onNestExists();
          return true;
        }}
      >
        <CodeField label="Code de l'étiquette" value={labelCode} onChange={setLabelCode} />
        <NameField label="Nom du nid" value={nestName} onChange={setNestName} />
        <SecretField
          label="Code de sécurité"
          value={securityCode}
          onChange={setSecurityCode}
          hint="8 caractères au moins. Il sera demandé à chaque nouvel appareil."
        />
        <SecretField label="Code de sécurité, encore une fois" value={again} onChange={setAgain} />
        <NameField label="Ton prénom" value={personName} onChange={setPersonName} />
        <NameField label="Nom de l'appareil" value={deviceName} onChange={onDeviceName} />
      </EntryForm>
    </>
  );
}
