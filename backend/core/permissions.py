from rest_framework.permissions import SAFE_METHODS, BasePermission


def is_admin(user):
    return bool(user and user.is_authenticated and (user.role == 'ADMIN' or user.is_superuser))


def user_manages_team(user, team):
    """Admins manage everything; CLUB users manage their own team;
    FEDERATION users manage national teams of their country."""
    if team is None:
        return is_admin(user)
    if is_admin(user):
        return True
    if not (user and user.is_authenticated):
        return False
    if user.role == 'CLUB' and user.team_id:
        return user.team_id == team.id
    if user.role == 'FEDERATION' and user.country_id:
        return bool(team.is_national_team) and team.country_id == user.country_id
    return False


def user_can_set_swimmer_photo(user, swimmer):
    """Who may put a photo on a swimmer: an admin; a club or academy account
    for the swimmers on its roster (current club, or raced for it); a
    federation account for the swimmers of its country."""
    if is_admin(user):
        return True
    if not (user and user.is_authenticated) or swimmer.is_relay_team:
        return False
    if user.role == 'CLUB' and user.team_id:
        from championships.models import Result
        from teams.models import Team
        name = (Team.objects.filter(pk=user.team_id).values_list('name', flat=True).first() or '').strip()
        if not name:
            return False
        return ((swimmer.club or '').strip().lower() == name.lower()
                or Result.objects.filter(swimmer_id=swimmer.pk, team__iexact=name).exists())
    if user.role == 'FEDERATION' and user.country_id:
        return swimmer.nationality_id == user.country_id
    return False


def user_can_edit_coach(user, coach):
    """Who may edit a coach row and its résumé children: an admin; the
    team-portal manager of the coach's team; the coach's own account."""
    if is_admin(user):
        return True
    if not (user and user.is_authenticated) or coach is None:
        return False
    if getattr(user, 'coach_id', None) and user.coach_id == coach.id:
        return True
    team = getattr(coach, 'team', None)
    return team is not None and user_manages_team(user, team)


def user_can_edit_referee(user, referee):
    """Who may edit a referee row and its résumé children: an admin or the
    referee's own account (referees have no team, so no portal manager)."""
    if is_admin(user):
        return True
    if not (user and user.is_authenticated) or referee is None:
        return False
    return bool(getattr(user, 'referee_id', None) and user.referee_id == referee.id)


class CanManageCoach(BasePermission):
    """Coaches directory + résumé rows (Experience/Education/Certification).
    Reads for everyone. Writes for admins, the team-portal manager of the
    coach's team, and the coach's own self-claimed account. Creating a new
    Coach needs a managed `team`; creating a child row needs edit rights on
    the `coach` it hangs off — a self-claimed coach can only touch own rows."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if is_admin(user):
            return True
        if getattr(view, 'action', None) == 'create':
            coach_id = request.data.get('coach')
            if coach_id:
                from coaches.models import Coach
                return user_can_edit_coach(user, Coach.objects.filter(pk=coach_id).first())
            team_id = request.data.get('team')
            if team_id:
                from teams.models import Team
                return user_manages_team(user, Team.objects.filter(pk=team_id).first())
            return False
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        coach = obj if obj.__class__.__name__ == 'Coach' else getattr(obj, 'coach', None)
        return user_can_edit_coach(request.user, coach)


class CanManageReferee(BasePermission):
    """Referees directory + résumé rows. Reads for everyone. Writes for
    admins and the referee's own self-claimed account. Creating a new Referee
    stays admin-only; creating a child row needs edit rights on its `referee`."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if is_admin(user):
            return True
        if getattr(view, 'action', None) == 'create':
            ref_id = request.data.get('referee')
            if ref_id:
                from referees.models import Referee
                return user_can_edit_referee(user, Referee.objects.filter(pk=ref_id).first())
            return False
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        referee = obj if obj.__class__.__name__ == 'Referee' else getattr(obj, 'referee', None)
        return user_can_edit_referee(request.user, referee)


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return is_admin(request.user)


class IsAdminOrReadOnly(BasePermission):
    """Global default: public reads, admin-only writes."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return is_admin(request.user)


class CanEditOwnSwimmer(BasePermission):
    """Reads for everyone; writes for admins or the swimmer's linked account."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        if is_admin(request.user):
            return True
        return getattr(request.user, 'swimmer_id', None) == obj.id


class CanManageOwnAcademy(BasePermission):
    """Reads for everyone. Creates are admin-only; object writes for
    admins or the ACADEMY account linked to that academy."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        if is_admin(request.user):
            return True
        if not (request.user and request.user.is_authenticated
                and request.user.role == 'ACADEMY'):
            return False
        # An academy account may edit its own page and upload a logo (the
        # upload-logo action is a POST), but must NOT create or delete
        # academies — those stay admin-only.
        return getattr(view, 'action', None) not in ('create', 'destroy')

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        if is_admin(request.user):
            return True
        return (getattr(request.user, 'role', None) == 'ACADEMY'
                and request.user.academy_id == obj.id
                and getattr(view, 'action', None) != 'destroy')


class CanManageOwnFederation(BasePermission):
    """Countries: reads for everyone, everything for admins. A FEDERATION
    account may PATCH its own country, and only the federation_* contact and
    social fields (the view enforces the field list)."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS or is_admin(request.user):
            return True
        return bool(request.user and request.user.is_authenticated
                    and request.user.role == 'FEDERATION' and request.method == 'PATCH')

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS or is_admin(request.user):
            return True
        return request.user.role == 'FEDERATION' and request.user.country_id == obj.id


class CanManageTrainingSession(BasePermission):
    """Reads for everyone. Writes for admins, CLUB/FEDERATION accounts on
    their own team's sessions, and ACADEMY accounts on their academy's."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if is_admin(user):
            return True
        if request.method == 'POST':
            team_id = request.data.get('team')
            academy_id = request.data.get('academy')
            if team_id:
                from teams.models import Team
                return user_manages_team(user, Team.objects.filter(pk=team_id).first())
            if academy_id:
                return (getattr(user, 'role', None) == 'ACADEMY'
                        and str(user.academy_id) == str(academy_id))
            return False
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if is_admin(user):
            return True
        if obj.team_id:
            return user_manages_team(user, obj.team)
        if obj.academy_id:
            return (getattr(user, 'role', None) == 'ACADEMY'
                    and user.academy_id == obj.academy_id)
        return False


class CanManageTeamPortal(BasePermission):
    """Reads for everyone. Creates require a `team` the user manages.
    Object writes require managing the object's team (or the team itself)."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        if not (request.user and request.user.is_authenticated):
            return False
        if is_admin(request.user):
            return True
        if request.method == 'POST' and getattr(view, 'action', None) == 'create':
            team_id = request.data.get('team')
            if not team_id:
                return False
            from teams.models import Team
            team = Team.objects.filter(pk=team_id).first()
            return user_manages_team(request.user, team)
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        if obj.__class__.__name__ == 'Team':
            team = obj
        elif hasattr(obj, 'team'):
            team = obj.team
        elif hasattr(obj, 'album'):  # MediaItem → Album → Team
            team = getattr(obj.album, 'team', None)
        else:
            team = None
        if not user_manages_team(request.user, team):
            return False
        # an owner may not hand their coach / article / board member to
        # another team by changing its `team`
        new_team = request.data.get('team') if hasattr(request, 'data') else None
        if (new_team not in (None, '') and obj.__class__.__name__ != 'Team'
                and str(new_team) != str(getattr(team, 'pk', '')) and not is_admin(request.user)):
            from teams.models import Team
            return user_manages_team(request.user, Team.objects.filter(pk=new_team).first())
        return True
