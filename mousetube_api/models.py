# Created by Nicolas Torquet at 09/01/2025
# torquetn@igbmc.fr
# Modified by Laurent Bouri 04/2025
# bouril@igbmc.fr
# Copyright: CNRS - INSERM - UNISTRA - ICS - IGBMC
# CNRS - Mouse Clinical Institute
# PHENOMIN, CNRS UMR7104, INSERM U964, Université de Strasbourg
# Code under GPL v3.0 licence

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django_countries.fields import CountryField


class Laboratory(models.Model):
    """
    Represents a laboratory or research unit.

    Fields:
        name (CharField): Name of the laboratory.
        institution (CharField): Institution name (e.g., university, company).
        unit (CharField): Organizational unit or department (optional).
        address (CharField): Physical address of the laboratory.
        country (CountryField): Country where the laboratory is located.
        created_at (DateTimeField): Timestamp when the laboratory was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the laboratory record.
    """

    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("waiting validation", "Waiting validation"),
        ("validated", "Validated"),
    ]
    name = models.CharField(max_length=255)
    institution = models.CharField(max_length=255, blank=True, null=True)
    unit = models.CharField(max_length=255, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    organization = models.ForeignKey(
        "OntologyTerm",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="laboratories",
        help_text="The organization in the ROR registry.",
    )
    country = CountryField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="laboratory_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Laboratory"
        verbose_name_plural = "Laboratories"


class TwoFactor(models.Model):
    """The two-factor authentication (TOTP) of an administrator, see utils/two_factor.py.

    shortcut: the secret is kept in clear (it must be read back to check a code); encrypt it if the
    database is ever shared with something less trusted than the server.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name="two_factor", on_delete=models.CASCADE
    )
    secret = models.CharField(max_length=32)
    confirmed = models.BooleanField(default=False)  # a first code was given back
    last_step = models.BigIntegerField(
        default=0
    )  # newest code used: none is accepted twice
    recovery_codes = models.JSONField(default=list)  # sha256 of the codes not used yet
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} ({'on' if self.confirmed else 'not confirmed'})"


class News(models.Model):
    """A news of the home page, written by an administrator in the "News" page of the site."""

    date = models.DateField(default=timezone.localdate)
    title = models.CharField(max_length=200)
    # plain text with a few marks: **bold**, [words](https://...), "- " lists...
    text = models.TextField(max_length=2000)
    link = models.URLField(
        max_length=500, blank=True
    )  # http(s) only, see the serializer
    is_published = models.BooleanField(default=True)  # unchecked: a draft
    # written by utils/news_image.py only; shown on the news pages, not on the home page
    image = models.ImageField(blank=True, upload_to="news")
    image_alt = models.CharField(max_length=200, blank=True)  # for screen readers

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name_plural = "news"

    def __str__(self):
        return f"{self.date} {self.title}"


class NewsSettings(models.Model):
    """How the home page shows the news, chosen by an administrator. One row at most (pk=1)."""

    DISPLAYS = [("list", "List"), ("cards", "Cards"), ("carousel", "Carousel")]

    home_count = models.PositiveSmallIntegerField(
        default=3, validators=[MinValueValidator(1), MaxValueValidator(12)]
    )
    home_display = models.CharField(max_length=10, choices=DISPLAYS, default="carousel")

    class Meta:
        verbose_name_plural = "news settings"

    def __str__(self):
        return f"{self.home_count} news, {self.home_display}"


class UserProfile(models.Model):
    """
    Extended profile information for a user.

    Fields:
        user (OneToOneField): Linked user account.
        description (TextField): Optional textual description of the user.
        laboratory (ForeignKey): The laboratory or research unit the user belongs to.
        address (CharField): Physical address of the user.
        country (CountryField): Country of the user.
        orcid (CharField): ORCID researcher identifier.
        email_public (BooleanField): Whether the e-mail is shown to visitors (default: no).
        notify_validation, notify_publication (BooleanField): the optional e-mails the user receives.
        sessions_revoked_at (DateTimeField): Sign-ins made up to this moment are no longer valid (log out of all devices, change of password).
        administrator (BooleanField): Whether the user has admin privileges.
        date_joined (DateTimeField): Timestamp when the profile was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created this profile.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="user_profile",
        on_delete=models.CASCADE,
    )
    description = models.TextField(blank=True, null=True)
    laboratory = models.ForeignKey(
        Laboratory, on_delete=models.CASCADE, null=True, blank=True
    )
    address = models.CharField(max_length=255, blank=True, null=True)
    country = CountryField(blank=True, null=True)
    orcid = models.CharField(max_length=255, blank=True, null=True)
    administrator = models.BooleanField(blank=True, null=True)
    date_joined = models.DateTimeField(auto_now_add=True, null=True)

    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="userprofile_created_by",
        on_delete=models.SET_NULL,
    )
    VIEW_MODE_CHOICES = [
        ("cards", "Cards"),
        ("table", "Table"),
    ]
    view_mode = models.CharField(
        max_length=10, choices=VIEW_MODE_CHOICES, default="cards"
    )
    sessions_revoked_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Sign-ins made up to this moment are no longer valid "
        "(log out of all devices, change of password).",
    )
    email_public = models.BooleanField(
        default=False,
        help_text="Show the e-mail address next to the recordings of this user "
        "(hidden from everybody else by default).",
    )
    notify_validation = models.BooleanField(
        default=True,
        help_text="E-mail when an administrator validates, or sends back, what the user submitted.",
    )
    notify_publication = models.BooleanField(
        default=True,
        help_text="E-mail when the publication of a session on the repository is done or fails.",
    )

    def __str__(self):
        return self.user.username if self.user else "No user"

    class Meta:
        verbose_name = "UserProfile"
        verbose_name_plural = "UserProfiles"


class Contact(models.Model):
    """
    Represents a contact person or entity.

    Attributes:
        last_name (str): The last name of the contact.
        first_name (str): The first name of the contact.
        email (str): The email address of the contact.
        unit (str, optional): The unit the contact belongs to.
        institution (str, optional): The institution the contact belongs to.
        address (str, optional): The physical address of the contact.
        country (str, optional): The country of the contact.
        status (str): The status of the contact (draft, waiting validation, validated).
        created_at (DateTimeField): Timestamp when the contact entry was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the contact entry.
    """

    last_name = models.CharField(max_length=255, blank=True, null=True)
    first_name = models.CharField(max_length=255, blank=True, null=True)
    email = models.EmailField()
    unit = models.CharField(max_length=255, blank=True, null=True)
    institution = models.CharField(max_length=255, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    country = CountryField(blank=True, null=True)
    status = models.CharField(
        max_length=20,
        choices=[
            ("draft", "Draft"),
            ("waiting validation", "Waiting validation"),
            ("validated", "Validated"),
        ],
        default="draft",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="contact_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.last_name or f"Contact #{self.id}"

    class Meta:
        verbose_name = "Contact"
        verbose_name_plural = "Contacts"


class OntologyTerm(models.Model):
    """A term of an ontology (or an organization of the ROR registry), checked at the source.

    The identifier is a CURIE (PATO:0000384, NCBITaxon:10090, ROR:0015ws592). Records point
    to it from the fields where a controlled vocabulary exists, next to their free text.
    """

    curie = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=255)
    ontology = models.CharField(
        max_length=32
    )  # lower case prefix: pato, ncbitaxon, ror...
    iri = models.URLField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.label} ({self.curie})"

    class Meta:
        ordering = ["ontology", "label"]


class Species(models.Model):
    """
    Represents a biological species relevant to the data.

    Fields:
        name (CharField): Scientific or common name of the species.
        created_at (DateTimeField): Timestamp when the species entry was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the species entry.
    """

    name = models.CharField(max_length=255, unique=True)
    ontology_term = models.ForeignKey(
        OntologyTerm,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="species",
        help_text="NCBI Taxonomy term of the species.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="species_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Species"
        verbose_name_plural = "Species"


class Strain(models.Model):
    """
    Represents a strain of a mouse.

    Attributes:
        name (str): The name of the strain.
        background (str): The genetic background of the strain.
        species (Species): The species associated with the strain.
        bibliography (str, optional): Bibliographical references related to the strain.
        status (str): The status of the strain (draft, waiting validation, validated).
        created_at (DateTimeField): Timestamp when the species entry was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the species entry.
    """

    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("waiting validation", "Waiting validation"),
        ("validated", "Validated"),
    ]

    name = models.CharField(max_length=255, unique=True)
    background = models.CharField(max_length=255)
    species = models.ForeignKey(Species, on_delete=models.CASCADE)
    ontology_term = models.ForeignKey(
        OntologyTerm,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="strains",
        help_text="Experimental Factor Ontology (EFO) term of the strain.",
    )
    bibliography = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="strain_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        """
        Returns the name of the strain as a string.

        Returns:
            str: The name of the strain.
        """
        return self.name

    class Meta:
        verbose_name = "Strain"
        verbose_name_plural = "Strains"


class AnimalProfile(models.Model):
    """
    Represents the profile of animal used in experiments.

    Attributes:
        name (str): Made from the fields, never typed (see utils/animal_profiles.py).
        fingerprint (str): Hash of every field: the same fields give the same profile.
        description (str, optional): A description of the animal profil.
        strain (Strain): The strain associated with the animal profil.
        sex (str, optional): The sex of the subject.
        age (str, optional): The age of the animal.
        genotype (str, optional): The genotype of the animal.
        treatment (str, optional): The treatment applied to the animal.
        diet (str, optional): The diet of the animal (EFO term in `diet_term`).
        status (str): The status of the animal profil (draft, waiting validation, validated).
        created_at (DateTimeField): Timestamp when the animal profil was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the animal profil entry.
    """

    SEX_CHOICES = [
        ("male", "Male"),
        ("female", "Female"),
    ]

    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("waiting validation", "Waiting validation"),
        ("validated", "Validated"),
    ]

    # made from the fields (see utils/animal_profiles.py): nobody names a profile
    name = models.CharField(max_length=255, editable=False)
    # the hash of every field: the same fields, the same profile
    fingerprint = models.CharField(
        max_length=64, blank=True, default="", db_index=True, editable=False
    )
    description = models.TextField(blank=True, null=True)
    strain = models.ForeignKey(Strain, on_delete=models.CASCADE)
    sex = models.CharField(max_length=6, choices=SEX_CHOICES)
    age = models.CharField(
        max_length=32,
        choices=[
            ("pup", "pup"),
            ("juvenile", "juvenile"),
            ("adult", "adult"),
        ],
        default="adult",
    )
    genotype = models.CharField(max_length=255)
    treatment = models.CharField(max_length=255, null=True, blank=True)
    diet = models.CharField(max_length=255, null=True, blank=True)
    sex_term = models.ForeignKey(
        OntologyTerm,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="animal_profiles_sex",
        help_text="PATO term of the sex.",
    )
    age_term = models.ForeignKey(
        OntologyTerm,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="animal_profiles_age",
        help_text="Developmental stage (MmusDv) when the age class is not precise enough.",
    )
    treatment_term = models.ForeignKey(
        OntologyTerm,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="animal_profiles_treatment",
        help_text="ChEBI term of the compound of the treatment.",
    )
    diet_term = models.ForeignKey(
        OntologyTerm,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="animal_profiles_diet",
        help_text="Experimental Factor Ontology (EFO) term of the diet.",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="animalprofile_created_by",
        on_delete=models.SET_NULL,
    )

    def save(self, *args, **kwargs):
        from mousetube_api.utils import animal_profiles

        self.fingerprint = animal_profiles.fingerprint(animal_profiles.values_of(self))
        self.name = animal_profiles.display_name(self, self.fingerprint)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = {*update_fields, "name", "fingerprint"}
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Animal Profile"
        verbose_name_plural = "Animal Profiles"


class Subject(models.Model):
    """
    Represents a subject (mouse) in the system.

    Attributes:
        name (str): The name of the subject.
        origin (str, optional): The origin of the subject.
        cohort (str, optional): The group the subject belongs to.
        animal_profile (AnimalProfile, optional): The profil of the animals used.
        created_at (DateTimeField): Timestamp when the animal profil was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the animal profil entry.
    """

    name = models.CharField(max_length=255, unique=True)
    identifier = models.CharField(max_length=255, blank=True, null=True)
    cohort = models.CharField(max_length=255, blank=True, null=True)
    origin = models.CharField(max_length=255, blank=True, null=True)
    animal_profile = models.ForeignKey(
        AnimalProfile, on_delete=models.CASCADE, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="subject_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        """
        Returns the name of the subject.

        Returns:
            str: The name of the subject.
        """
        return self.name

    class Meta:
        verbose_name = "Subject"
        verbose_name_plural = "Subjects"


class Protocol(models.Model):
    """
    Represents an experimental protocol.

    Attributes:
        name (str): The name of the protocol.
        animals_sex (str, optional): The sex of the animals used in the protocol.
        animals_age (str, optional): The age of the animals used in the protocol.
        animals_housing (str, optional): The housing conditions of the animals.
        context_number_of_animals (int, optional): The number of animals in the context.
        context_duration (str, optional): The duration of the context.
        context_cage (str, optional): The type of cage used in the context.
        context_bedding (str, optional): Whether bedding is used in the context.
        context_light_cycle (str, optional): The light cycle during the experiment.
        status (str): The status of the protocol (draft, waiting validation, validated).
        created_at (DateTimeField): Timestamp when the protocol was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the protocol entry.
    """

    STATUS = [
        ("draft", "Draft"),
        ("waiting validation", "Waiting validation"),
        ("validated", "Validated"),
    ]
    name = models.CharField(max_length=255, editable=False, unique=True)
    # Animals
    animals_sex = models.CharField(
        max_length=32,
        choices=[
            ("male(s)", "male(s)"),
            ("female(s)", "female(s)"),
            ("male(s) & female(s)", "male(s) & female(s)"),
            ("unspecified", "unspecified"),
        ],
    )
    animals_age = models.CharField(
        max_length=32,
        choices=[
            ("pup", "pup"),
            ("juvenile", "juvenile"),
            ("adult", "adult"),
            ("unspecified", "unspecified"),
        ],
    )
    animals_housing = models.CharField(
        max_length=32,
        choices=[
            ("grouped", "grouped"),
            ("isolated", "isolated"),
            ("grouped & isolated", "grouped & isolated"),
            ("unspecified", "unspecified"),
        ],
    )

    # Context
    # context_number_of_animals = models.PositiveIntegerField()
    context_number_of_animals = models.CharField(
        max_length=15,
        choices=[
            ("1", "1"),
            ("2", "2"),
            ("3", "3"),
            ("4", "4"),
            (">4", ">4"),
            ("unspecified", "unspecified"),
        ],
    )

    context_duration = models.CharField(
        max_length=32,
        choices=[
            ("short term (<1h)", "short term (<1h)"),
            ("mid term (<1day)", "mid term (<1day)"),
            ("long term (>=1day)", "long term (>=1day)"),
            ("unspecified", "unspecified"),
        ],
    )
    context_cage = models.CharField(
        max_length=64,
        choices=[
            ("unfamiliar test cage", "unfamiliar test cage"),
            ("familiar test cage", "familiar test cage"),
            ("home cage", "home cage"),
            ("unspecified", "unspecified"),
        ],
    )
    context_bedding = models.CharField(
        max_length=16,
        choices=[
            ("bedding", "bedding"),
            ("no bedding", "no bedding"),
            ("unspecified", "unspecified"),
        ],
    )
    context_light_cycle = models.CharField(
        max_length=15,
        choices=[
            ("day", "day"),
            ("night", "night"),
            ("both", "both"),
            ("unspecified", "unspecified"),
        ],
    )
    status = models.CharField(max_length=20, choices=STATUS, default="draft")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="protocol_created_by",
        on_delete=models.SET_NULL,
    )

    def code_name(self):
        """The name of a protocol says its 8 fields: two protocols alike have the same one."""
        SEX_MAP = {"male(s)": "M", "female(s)": "F", "male(s) & female(s)": "M+F"}
        AGE_MAP = {"pup": "P", "juvenile": "J", "adult": "A", "unspecified": "U"}
        HOUSING_MAP = {"grouped": "G", "isolated": "I", "grouped & isolated": "G+I"}
        DURATION_MAP = {
            "short term (<1h)": "S",
            "mid term (<1day)": "M",
            "long term (>=1day)": "L",
        }
        CAGE_MAP = {
            "unfamiliar test cage": "UC",
            "familiar test cage": "FC",
            "home cage": "HC",
        }
        BEDDING_MAP = {
            "bedding": "B",
            "no bedding": "NB",
        }
        LIGHT_MAP = {
            "day": "D",
            "night": "N",
            "both": "B",
        }
        # "unspecified" (a valid choice) has no entry in the maps: code "U", not a KeyError
        return (
            f"{self.context_number_of_animals}{SEX_MAP.get(self.animals_sex, 'U')}{AGE_MAP[self.animals_age]}{HOUSING_MAP.get(self.animals_housing, 'U')}_"
            f"{DURATION_MAP.get(self.context_duration, 'U')}_"
            f"{CAGE_MAP.get(self.context_cage, 'U')}{BEDDING_MAP.get(self.context_bedding, 'U')}{LIGHT_MAP.get(self.context_light_cycle, 'U')}"
        )

    def save(self, *args, **kwargs):
        self.name = self.code_name()
        self.status = "validated"
        super().save(*args, **kwargs)

    def __str__(self):
        """
        Returns the name of the protocol.

        Returns:
            str: The name of the protocol.
        """
        return self.name

    class Meta:
        verbose_name = "Protocol"
        verbose_name_plural = "Protocols"


class Reference(models.Model):
    """
    Model representing a reference (e.g., research paper, article, or website).

    Attributes:
        name (str): The name of the reference (e.g., title of a paper).
        description (str): A detailed description of the reference.
        url (str): The URL pointing to the reference, if available.
        doi (str): The DOI (Digital Object Identifier) of the reference, if applicable.
        status (str): The current status of the reference (draft, waiting validation, validated).
        created_at (DateTimeField): Timestamp when the reference was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the reference entry.

    Meta:
        verbose_name (str): Human-readable name for the model.
        verbose_name_plural (str): Plural version of the human-readable name.
    """

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    url = models.URLField(max_length=255, blank=True, null=True)
    doi = models.CharField(max_length=255, blank=True, null=True)
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("waiting validation", "Waiting Validation"),
        ("validated", "Validated"),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="reference_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Reference"
        verbose_name_plural = "References"


class Software(models.Model):
    """
    Model representing a software tool, which can be used for acquisition, analysis, or both.

    Attributes:
        name (str): The name of the software tool.
        type (str): The type of the software, categorized as 'acquisition', 'analysis', or both.
        made_by (str): The entity or individual who created the software.
        description (str): A description of the software, including its functionality.
        technical_requirements (str): The technical requirements for using the software.
        references (ManyToManyField): A list of references and tutorials related to the software.
        status (str): The current status of the software (draft, waiting validation, validated).
        created_at (DateTimeField): Timestamp when the software record was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the software record.

    Meta:
        verbose_name (str): Human-readable name for the model.
        verbose_name_plural (str): Plural version of the human-readable name.
    """

    CHOICES_SOFTWARE = (
        ("acquisition", "acquisition"),
        ("analysis", "analysis"),
        ("acquisition and analysis", "acquisition and analysis"),
    )

    CHOICES_SOFTWARE_STATUS = (
        ("draft", "draft"),
        ("waiting validation", "waiting validation"),
        ("validated", "validated"),
    )

    name = models.CharField(max_length=255)
    type = models.CharField(
        max_length=255, null=True, default="acquisition", choices=CHOICES_SOFTWARE
    )
    made_by = models.TextField(default="", blank=True)
    description = models.TextField(default="", blank=True)
    technical_requirements = models.TextField(default="", blank=True)
    references = models.ManyToManyField(Reference, related_name="software", blank=True)
    status = models.CharField(
        max_length=50, null=True, default="draft", choices=CHOICES_SOFTWARE_STATUS
    )
    contacts = models.ManyToManyField(Contact, related_name="software", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="software_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.name

    def get_versions(self):
        return self.versions.all()

    class Meta:
        verbose_name = "Software"
        verbose_name_plural = "Software"


class SoftwareVersion(models.Model):
    """
    Represents a specific version of a software tool.

    Attributes:
        software (Software): The software to which this version belongs.
        version (str): The version number or identifier of the software.
        release_date (DateField): The date when this version was released.
        created_at (DateTimeField): Timestamp when the software version was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the software version entry.
    """

    software = models.ForeignKey(
        Software, on_delete=models.CASCADE, related_name="versions"
    )
    version = models.CharField(max_length=255, blank=True, null=True)
    release_date = models.DateField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="software_version_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return f"{self.software.name} - {self.version}"

    class Meta:
        verbose_name = "Software Version"
        verbose_name_plural = "Software Versions"


class Hardware(models.Model):
    """
    Describes a hardware component used in data collection or playback.

    Fields:
        name (CharField): Name of the hardware.
        type (CharField): Type of hardware (microphone, speaker, etc.).
        made_by (TextField): Manufacturer or source of the hardware.
        description (TextField): Optional details about the hardware.
        references (ManyToManyField): References or publications related to the hardware.
        status (CharField): The current status of the hardware (draft, waiting validation, validated).
        created_at (DateTimeField): Timestamp when the hardware record was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the hardware record.
    """

    CHOICES_HARDWARE_STATUS = (
        ("draft", "draft"),
        ("waiting validation", "waiting validation"),
        ("validated", "validated"),
    )

    CHOICES_HARDWARE = (
        ("soundcard", "soundcard"),
        ("microphone", "microphone"),
        ("speaker", "speaker"),
        ("amplifier", "amplifier"),
    )

    name = models.CharField(max_length=255)
    type = models.CharField(
        max_length=255, null=True, default="", choices=CHOICES_HARDWARE
    )
    made_by = models.TextField(default="", blank=True)
    description = models.TextField(default="", blank=True)
    references = models.ManyToManyField(
        Reference, related_name="harware_reference", blank=True
    )
    status = models.CharField(
        max_length=50, null=True, default="draft", choices=CHOICES_HARDWARE_STATUS
    )
    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="hardware_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Hardware"
        verbose_name_plural = "Hardware"


class Study(models.Model):
    """Represents a study or research project.

    Attributes:
        name (str): The name of the study.
        description (str): A description of the study.
        start_date (DateField, optional): The start date of the study.
        end_date (DateField, optional): The end date of the study.
        created_at (DateTimeField): Timestamp when the experiment was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the experiment record.
    """

    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("waiting validation", "Waiting validation"),
        ("validated", "Validated"),
    ]

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    start_date = models.DateField(blank=True, null=True)
    end_date = models.DateField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="study_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        """
        Returns the name of the study.

        Returns:
            str: The name of the study.
        """
        return self.name

    class Meta:
        verbose_name = "Study"
        verbose_name_plural = "Studies"


class RecordingSession(models.Model):
    """
    Represents an experiment.

    Attributes:
        name (str): The name of the experiment.
        is_multiple (bool): Indicates if the experiment represents multiple recording sessions.
        protocol (Protocol): The protocol associated with the experiment.
        studies (ManyToManyField): The studies associated with the experiment.
        description (str, optional): A description of the experiment.
        date (date, optional): The date of the experiment.
        status (str, optional): The status of the experiment.
        duration (int, optional): The duration of the experiment in seconds.
        temperature (str, optional): The temperature during the experiment.
        equipment_acquisition_hardware_soundcard (ManyToManyField): Soundcards used for data acquisition.
        equipment_acquisition_hardware_speaker (ManyToManyField): Speakers used for data acquisition.
        equipment_acquisition_hardware_amplifier (ManyToManyField): Amplifiers used for data acquisition.
        equipment_acquisition_hardware_microphone (ManyToManyField): Microphones used for data acquisition.
        animal_profiles (ManyToManyField): The animal profiles used in the experiment.
        equipment_channels (str, optional): The number of microphones used for recording.
        equipment_sound_isolation (str, optional): The presence of a sound attenuating chamber.
        laboratory (str, optional): The laboratory where the experiment was conducted.
        created_at (DateTimeField): Timestamp when the experiment was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the experiment record.
    """

    CHANNEL_CHOICES = [
        ("mono", "Mono"),
        ("stereo", "Stereo"),
        ("more than 2", "More than 2"),
    ]

    SOUND_ISOLATION_CHOICES = [
        ("soundproof room", "Soundproof room"),
        ("soundproof cage", "Soundproof cage"),
        ("no specific sound isolation", "No specific sound isolation"),
    ]

    # draft -> (sharing asks for a review when the session uses entries nobody
    # validated yet) waiting validation -> shared -> published (deposited with a DOI)
    STATUS = [
        ("draft", "Draft"),
        ("waiting validation", "Waiting validation"),
        ("shared", "Shared"),
        ("published", "Published"),
    ]

    name = models.CharField(max_length=255)
    is_multiple = models.BooleanField(
        default=False,
        help_text=(
            "If checked, this represents a multiple/plural recording session "
            "with no precise start date."
        ),
    )
    protocol = models.ForeignKey(
        Protocol, on_delete=models.SET_NULL, null=True, blank=True
    )
    studies = models.ManyToManyField(
        Study, blank=True, related_name="recording_sessions"
    )
    description = models.TextField(blank=True, null=True)
    date = models.DateTimeField(blank=True, null=True)
    behavior_terms = models.ManyToManyField(
        OntologyTerm,
        blank=True,
        related_name="recording_sessions",
        help_text="Behaviors recorded, as terms of the Neuro Behavior Ontology.",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS,
        default="draft",
    )

    # what the repository says about the published record of this session: the DOI that stays
    # the same across versions, and whether the record follows the edits made here
    ZENODO_STATES = [
        ("synced", "up to date"),
        ("pending", "update in progress"),
        ("blocked", "waits for the validation of new entries"),
        ("failed", "update failed"),
    ]
    concept_doi = models.CharField(max_length=255, blank=True, default="")
    zenodo_state = models.CharField(
        max_length=16, choices=ZENODO_STATES, blank=True, default=""
    )
    zenodo_message = models.CharField(max_length=500, blank=True, default="")

    # Publication that follows the validation: while the session waits for an administrator, its
    # author may approve the preview of the publication; once the session is shared, it is
    # published as approved, unless what would be published is no longer what was approved.
    AUTO_PUBLISH_STATES = [
        ("approved", "approved, waits for the validation"),
        ("stale", "changed since it was approved"),
        ("publishing", "publishing"),
        ("done", "published"),
        ("failed", "failed"),
    ]
    auto_publish_state = models.CharField(
        max_length=12, choices=AUTO_PUBLISH_STATES, blank=True, default=""
    )
    auto_publish_message = models.CharField(max_length=500, blank=True, default="")
    auto_publish_repository = models.ForeignKey(
        "Repository", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    auto_publish_payload = models.JSONField(
        null=True, blank=True, help_text="The metadata the author approved."
    )
    auto_publish_digest = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="What would have been published when it was approved.",
    )
    duration = models.PositiveIntegerField(
        blank=True, null=True, help_text="Duration in seconds"
    )
    laboratory = models.ForeignKey(
        Laboratory,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recording_sessions_temp",
    )
    animal_profiles = models.ManyToManyField(
        AnimalProfile, blank=True, related_name="animal_profiles"
    )
    context_temperature_value = models.CharField(blank=True, null=True, max_length=16)
    context_temperature_unit = models.CharField(
        max_length=4,
        choices=[("°C", "°C"), ("°F", "°F")],
        blank=True,
        null=True,
        default="°C",
    )
    context_brightness = models.FloatField(help_text="in Lux", blank=True, null=True)
    equipment_acquisition_software = models.ManyToManyField(
        SoftwareVersion,
        blank=True,
        related_name="recording_sessions_as_software",
        limit_choices_to={
            "software__type__in": ["acquisition", "acquisition and analysis"]
        },
        help_text="Software versions used for acquisition.",
    )
    equipment_acquisition_hardware_soundcards = models.ManyToManyField(
        Hardware,
        blank=True,
        related_name="recording_sessions_as_soundcard",
        limit_choices_to={"type": "soundcard"},
        help_text="Soundcards used for acquisition.",
    )
    equipment_acquisition_hardware_speakers = models.ManyToManyField(
        Hardware,
        blank=True,
        related_name="recording_sessions_as_speaker",
        limit_choices_to={"type": "speaker"},
        help_text="Speaker used for acquisition.",
    )
    equipment_acquisition_hardware_amplifiers = models.ManyToManyField(
        Hardware,
        blank=True,
        related_name="recording_sessions_as_amplifier",
        limit_choices_to={"type": "amplifier"},
        help_text="Amplifier used for acquisition.",
    )
    equipment_acquisition_hardware_microphones = models.ManyToManyField(
        Hardware,
        blank=True,
        related_name="recording_sessions_as_microphone",
        limit_choices_to={"type": "microphone"},
        help_text="Microphones used for acquisition.",
    )
    equipment_channels = models.CharField(
        max_length=20,
        choices=CHANNEL_CHOICES,
        help_text="Number of microphones used for recording",
        blank=True,
        null=True,
    )

    equipment_sound_isolation = models.CharField(
        max_length=30,
        choices=SOUND_ISOLATION_CHOICES,
        help_text="Presence of a sound attenuating chamber",
        blank=True,
        null=True,
    )
    references = models.ManyToManyField(
        Reference, related_name="recordingsession", blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="recording_session_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        """
        Returns the name of the experiment.

        Returns:
            str: The name of the experiment.
        """
        return self.name

    def clean(self):
        if self.pk:
            for software_version in self.equipment_acquisition_software.all():
                if software_version.software.type not in [
                    "acquisition",
                    "acquisition and analysis",
                ]:
                    raise ValidationError(
                        f"Software {software_version} is not valid for acquisition."
                    )

            for hardware in self.equipment_acquisition_hardware_soundcards.all():
                if hardware.type not in ["soundcard"]:
                    raise ValidationError(
                        f"Hardware {hardware.name} is not valid for acquisition."
                    )

            for hardware in self.equipment_acquisition_hardware_speakers.all():
                if hardware.type not in ["speaker"]:
                    raise ValidationError(
                        f"Hardware {hardware.name} is not valid for acquisition."
                    )

            for hardware in self.equipment_acquisition_hardware_amplifiers.all():
                if hardware.type not in ["amplifier"]:
                    raise ValidationError(
                        f"Hardware {hardware.name} is not valid for acquisition."
                    )

            for hardware in self.equipment_acquisition_hardware_microphones.all():
                if hardware.type not in ["microphone"]:
                    raise ValidationError(
                        f"Hardware {hardware.name} is not valid for acquisition."
                    )

        #  Check if protocol exist before recording session publication
        if self.status == "published" and self.protocol is None:
            raise ValidationError(
                "Cannot publish a recording session without a protocol."
            )
        #  Check date for multiple sessions
        if not self.is_multiple and self.date is None:
            raise ValidationError(
                "A single recording session must have a precise start date."
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Recording Session"
        verbose_name_plural = "Recording Sessions"
        constraints = [
            models.UniqueConstraint(
                fields=["name", "created_by"], name="unique_session_per_user"
            )
        ]


class Repository(models.Model):
    """
    Represents an external or internal data repository.

    Fields:
        name (CharField): Repository name.
        description (TextField): Optional description of the repository.
        logo (ImageField): Optional logo image.
        area (CountryField): Country or region associated with the repository.
        url (URLField): Main URL of the repository.
        url_api (URLField): URL to the repository's API endpoint.
        created_at (DateTimeField): Timestamp when the repository was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the repository record.
    """

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    logo = models.ImageField(blank=True, null=True, upload_to="logo")
    area = CountryField(blank=True, default="")
    url = models.URLField(blank=True, null=True)
    url_api = models.URLField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="repository_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Repository"
        verbose_name_plural = "Repositories"


class PublicationVersion(models.Model):
    """A version of the record of a session in a repository: each one has its own DOI."""

    recording_session = models.ForeignKey(
        RecordingSession, on_delete=models.CASCADE, related_name="publication_versions"
    )
    number = models.PositiveIntegerField()
    doi = models.CharField(max_length=255)
    record_id = models.CharField(
        max_length=64
    )  # the deposition / record in the repository
    url = models.URLField(max_length=255, blank=True, default="")
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("recording_session", "number")
        ordering = ["number"]

    def __str__(self):
        return f"{self.recording_session} v{self.number} ({self.doi})"


class File(models.Model):
    """
    Represents a file associated with an recording session or a subject.

    Attributes:
        recording_session (RecordingSession, optional): The experiment associated with the file.
        subject (Subject, optional): The subject associated with the file.
        number (int, optional): The number of vocalizations in a file.
        link (str, optional): The URL link to the file.
        notes (str, optional): Notes about the file.
        doi (str, optional): The DOI of the file.
        is_valid_link (bool): Whether the link is valid.
        downloads (int): The number of downloads for the file.
        repository (ForeignKey): Repositories associated with the file.
        date (date): The date of the file creation.
        sampling_rate (int): The sampling rate of the file.
        bit_depth (int): The bit depth of the file.
        size (int): The size of the file in bytes.
        spectrogram (ImageField): image of the spectrogram of the file: only admin can fill this field
        plot (ImageField): image of the plot of the file: only admin can fill this field. Useful for datasets
        created_at (DateTimeField): Timestamp when the file was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the file record.
    """

    FORMAT_CHOICES = [
        ("WAV", "WAV"),
        ("MP3", "MP3"),
        ("FLAC", "FLAC"),
        ("OGG", "OGG"),
        ("AIFF", "AIFF"),
        ("AVI", "AVI"),
        ("MP4", "MP4"),
        ("MOV", "MOV"),
        ("MKV", "MKV"),
        ("CSV", "CSV"),
        ("TXT", "TXT"),
        ("XLSX", "XLSX"),
        ("XLS", "XLS"),
        ("ZIP", "ZIP"),
        ("JPEG", "JPEG"),
        ("PNG", "PNG"),
        ("PDF", "PDF"),
        ("JSON", "JSON"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("done", "Done"),
        ("error", "Error"),
    ]
    name = models.CharField(max_length=255, blank=True, null=True)
    link = models.URLField(blank=True, null=True)
    recording_session = models.ForeignKey(
        RecordingSession, on_delete=models.CASCADE, blank=True, null=True
    )
    subjects = models.ManyToManyField(
        Subject,
        blank=True,
        related_name="files_m2m_temp",
        help_text="Temporary field to migrate subject relations",
    )
    date = models.DateField(blank=True, null=True)
    duration = models.FloatField(blank=True, null=True, help_text="Duration in seconds")
    format = models.CharField(
        max_length=10,
        choices=FORMAT_CHOICES,
        blank=True,
        null=True,
        help_text="File format (e.g., WAV, MP3)",
    )
    sampling_rate = models.PositiveIntegerField(blank=True, null=True)
    bit_depth = models.PositiveSmallIntegerField(
        choices=[(8, "8"), (16, "16"), (24, "24"), (32, "32")], blank=True, null=True
    )
    notes = models.TextField(blank=True, null=True)
    size = models.PositiveBigIntegerField(
        help_text="File size in bytes", blank=True, null=True
    )
    spectrogram = models.ImageField(blank=True, null=True)
    plot = models.ImageField(blank=True, null=True)
    deposit_images = models.BooleanField(
        default=False,
        help_text="Send the spectrogram and the plot to the repository with the record.",
    )
    doi = models.CharField(max_length=255, blank=True, null=True)
    number = models.IntegerField(blank=True, null=True)
    is_valid_link = models.BooleanField(default=False)
    downloads = models.IntegerField(default=0)
    repository = models.ForeignKey(
        Repository, on_delete=models.SET_NULL, null=True, blank=True
    )
    external_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="external ID of the repository (Zenodo, Figshare...)",
    )
    external_url = models.URLField(
        blank=True,
        null=True,
        help_text="Public URL of the file on the external repository (e.g., Zenodo record link).",
    )
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="pending",
    )
    celery_task_id = models.CharField(max_length=255, blank=True, null=True)
    # what went wrong, in words the user understands (set when status is "error")
    error_message = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    modified_at = models.DateTimeField(auto_now=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="file_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        """
        Returns the link to the file.

        Returns:
            str: The URL link to the file.
        """
        return self.link or self.doi or f"File {self.id}"

    class Meta:
        verbose_name = "File"
        verbose_name_plural = "Files"


class UsvDetection(models.Model):
    """The calls that a detection tool found in a file, as the authors of the file exported them.

    One row per file and tool, kept with the version and the settings of the tool: detectors do not
    agree, so people choose the one they trust. Each call has the same few columns whatever the tool
    (start, end, frequencies) and all the variables the tool gave, untouched, in `native`.
    """

    file = models.ForeignKey(
        File, on_delete=models.CASCADE, related_name="usv_detections"
    )
    tool = models.CharField(max_length=32, help_text="usvseg, deepsqueak...")
    tool_version = models.CharField(max_length=64, blank=True, default="")
    parameters = models.TextField(
        blank=True, default="", help_text="Settings of the run."
    )
    reference = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Publication of the tool (DOI).",
    )
    calls = models.JSONField(default=list)
    summary = models.JSONField(default=dict)
    source = models.CharField(
        max_length=500, blank=True, default="", help_text="Where the results come from."
    )
    deposit = models.BooleanField(
        default=False,
        help_text="Send the table of the author to the repository with the record.",
    )
    original = models.FileField(
        upload_to="usv_results/",
        blank=True,
        default="",
        help_text="The table as the author gave it: kept only when it is to be sent.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="usv_detections",
    )

    class Meta:
        unique_together = ("file", "tool")
        ordering = ("tool",)

    def __str__(self):
        return f"{self.tool} on {self.file_id}"


class Dataset(models.Model):
    """
    A collection of files grouped together with associated metadata.

    Fields:
        name (CharField): Name of the dataset.
        recording_session_list (ManyToManyField): List of recording sessions.
        description (TextField): Description of the dataset.
        link (CharField): External link or identifier for the dataset.
        doi (CharField): DOI of the dataset, if applicable.
        created_at (DateTimeField): Timestamp when the dataset was created.
        modified_at (DateTimeField): Last modification timestamp.
        created_by (ForeignKey): User who created the dataset.
    """

    name = models.CharField(max_length=255)
    recording_session_list = models.ManyToManyField(
        RecordingSession, related_name="dataset_recording_sessions", blank=True
    )
    description = models.TextField(blank=True, null=True)
    link = models.CharField(max_length=255, null=True, blank=True)
    doi = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        related_name="dataset_created_by",
        on_delete=models.SET_NULL,
    )

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Dataset"
        verbose_name_plural = "Datasets"


class Favorite(models.Model):
    """
    Represents a user's favorite item, which can be of any model type.
    Attributes:
        user (ForeignKey): The user who marked the item as a favorite.
        content_type (ForeignKey): The type of the favorited item.
        object_id (PositiveIntegerField): The ID of the favorited item.
        content_object (GenericForeignKey): The actual favorited item.
        created_at (DateTimeField): Timestamp when the favorite was created.
    """

    ALLOWED_MODELS = [
        "protocol",
        "hardware",
        "software",
        "animalprofile",
        "strain",
        "laboratory",
        "reference",
        "contact",
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="favorites"
    )
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        model_name = self.content_type.model
        if model_name not in self.ALLOWED_MODELS:
            raise ValidationError(f"Favorites of type '{model_name}' are not allowed.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    class Meta:
        unique_together = ("user", "content_type", "object_id")
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} favorite {self.content_object}"


class PageView(models.Model):
    """
    Represents a page view for tracking purposes.

    Attributes:
        path (str): The path of the page.
        date (date): The date of the page view.
        count (int): The number of views for the page on the given date.
    """

    path = models.CharField(max_length=255)
    date = models.DateField(auto_now_add=True)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("path", "date")
        verbose_name = "PageView"
        verbose_name_plural = "PageViews"

    def __str__(self):
        """
        Returns a string representation of the page view.

        Returns:
            str: The path, date, and count of the page view.
        """
        return f"{self.path} - {self.date} ({self.count})"
