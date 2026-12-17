import { apiClient } from './client';
import type {
  UserCreateRequest,
  UserRoleUpdateRequest,
  UserStatusUpdateRequest,
  UserSummary,
} from './types';

/** 管理员读取全部用户。 */
export async function listUsers() {
  return (await apiClient.get<UserSummary[]>('/users')).data;
}

/** 管理员创建新用户并指定角色。 */
export async function createUser(payload: UserCreateRequest) {
  return (await apiClient.post<UserSummary>('/users', payload)).data;
}

/** 管理员修改指定用户角色。 */
export async function updateUserRole(userId: number, payload: UserRoleUpdateRequest) {
  return (await apiClient.patch<UserSummary>(`/users/${userId}/role`, payload)).data;
}

/** 管理员启用或停用指定用户。 */
export async function updateUserStatus(userId: number, payload: UserStatusUpdateRequest) {
  return (await apiClient.patch<UserSummary>(`/users/${userId}/status`, payload)).data;
}